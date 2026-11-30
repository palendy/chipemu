"""Device models that live on the PC and talk to the emulated chip.

Firmware drives the chip's I2C/SPI/eMMC controller registers; the emulator
forwards each bus transaction here. Subclass these to model your own
sensors, PMICs, flashes, or to inject faults (NACKs, CRC errors, delays).
"""
from __future__ import annotations

import os
import threading
import time


# ---------------------------------------------------------------- I2C
class I2CDevice:
    """Base class for an I2C target. Override what you need."""

    def __init__(self, addr: int):
        self.addr = addr
        self.log = []          # (op, value) history for test assertions

    def on_start(self, read: bool):
        pass

    def on_write(self, byte: int) -> bool:
        """Return True to ACK."""
        return True

    def on_read(self) -> int:
        return 0xFF

    def on_stop(self):
        pass


class I2CEeprom(I2CDevice):
    """24Cxx-style EEPROM: first written byte(s) set the address pointer."""

    def __init__(self, addr=0x50, size=256, addr_bytes=1, init: bytes = b""):
        super().__init__(addr)
        self.mem = bytearray(b"\xff" * size)
        self.mem[:len(init)] = init
        self.addr_bytes = addr_bytes
        self.ptr = 0
        self._need = 0
        self._acc = 0

    def on_start(self, read):
        self.log.append(("start", "R" if read else "W"))
        if not read:
            self._need, self._acc = self.addr_bytes, 0

    def on_write(self, byte):
        self.log.append(("write", byte))
        if self._need:
            self._acc = (self._acc << 8) | byte
            self._need -= 1
            if not self._need:
                self.ptr = self._acc % len(self.mem)
        else:
            self.mem[self.ptr] = byte
            self.ptr = (self.ptr + 1) % len(self.mem)
        return True

    def on_read(self):
        b = self.mem[self.ptr]
        self.ptr = (self.ptr + 1) % len(self.mem)
        self.log.append(("read", b))
        return b

    def on_stop(self):
        self.log.append(("stop", None))


class I2CRegisterDevice(I2CDevice):
    """Sensor-style device: 8-bit register address then data, with callbacks."""

    def __init__(self, addr, regs: dict[int, int] | None = None):
        super().__init__(addr)
        self.regs = dict(regs or {})
        self.ptr = 0
        self._first = False

    def on_start(self, read):
        self._first = not read

    def on_write(self, byte):
        if self._first:
            self.ptr, self._first = byte, False
        else:
            self.regs[self.ptr] = byte
            self.ptr = (self.ptr + 1) & 0xFF
        return True

    def on_read(self):
        v = self.regs.get(self.ptr, 0)
        self.ptr = (self.ptr + 1) & 0xFF
        return v


# ---------------------------------------------------------------- SPI
class SPIDevice:
    def __init__(self):
        self.selected = False
        self.log = []

    def on_cs(self, active: bool):
        self.selected = active

    def on_xfer(self, mosi: int) -> int:
        return 0xFF


class SPINorFlash(SPIDevice):
    """Minimal SPI NOR: 9F RDID, 03 READ, 06 WREN, 04 WRDI, 05 RDSR, 02 PP, 20 SE(4K)."""

    def __init__(self, jedec_id=b"\xEF\x40\x18", size=16 << 20, image: str | None = None):
        super().__init__()
        self.jedec = bytes(jedec_id)
        self.mem = bytearray(b"\xff" * size)
        if image and os.path.exists(image):
            data = open(image, "rb").read()
            self.mem[:len(data)] = data
        self.wel = False
        self._reset_cmd()

    def _reset_cmd(self):
        self.cmd = None
        self.addr = 0
        self.nab = 0
        self.idx = 0

    def on_cs(self, active):
        super().on_cs(active)
        if not active and self.cmd == 0x20 and self.nab == 3 and self.wel:
            base = self.addr & ~0xFFF
            self.mem[base:base + 4096] = b"\xff" * 4096
            self.wel = False
        if not active and self.cmd == 0x02:
            self.wel = False
        self._reset_cmd()

    def on_xfer(self, b):
        if self.cmd is None:
            self.cmd = b
            self.log.append(("cmd", b))
            if b == 0x06:
                self.wel = True
            elif b == 0x04:
                self.wel = False
            return 0xFF
        c = self.cmd
        if c == 0x9F:
            r = self.jedec[self.idx] if self.idx < len(self.jedec) else 0
            self.idx += 1
            return r
        if c == 0x05:
            return 0x02 if self.wel else 0x00
        if c in (0x03, 0x02, 0x20):
            if self.nab < 3:
                self.addr = (self.addr << 8) | b
                self.nab += 1
                return 0xFF
            a = (self.addr + self.idx) % len(self.mem)
            self.idx += 1
            if c == 0x03:
                return self.mem[a]
            if c == 0x02 and self.wel:
                self.mem[a] &= b          # NOR: program only clears bits
            return 0xFF
        return 0xFF


# ---------------------------------------------------------------- eMMC
class EMMC:
    """eMMC card backed by an image file (512-byte blocks, sector addressing)."""

    BLK = 512
    ST_IDLE, ST_READY, ST_IDENT, ST_STBY, ST_TRAN, ST_DATA, ST_RCV = range(7)

    def __init__(self, image: str, size: int = 64 << 20, create=True):
        self.image = image
        if create and not os.path.exists(image):
            with open(image, "wb") as f:
                f.truncate(size)
        self.size = os.path.getsize(image)
        self.state = self.ST_IDLE
        self.rca = 0
        self.block_count = 0
        self._pending_write = None
        self.log = []
        self.cid = [0x15010044, 0x454D4D43, 0x01123456, 0x7800C100]  # fake CID
        self.csd = [0xD0270132, 0x0F5903FF, 0xF6DBFFEF, 0x8E40400D]

    def _status(self):
        return (self.state << 9) | (1 << 8)

    def ext_csd(self):
        e = bytearray(512)
        sec = self.size // self.BLK
        e[212:216] = sec.to_bytes(4, "little")   # SEC_COUNT
        e[192] = 8                                # EXT_CSD_REV (v5.1)
        e[196] = 0x57                             # DEVICE_TYPE
        return bytes(e)

    def _read(self, blk, n):
        with open(self.image, "rb") as f:
            f.seek(blk * self.BLK)
            d = f.read(n * self.BLK)
        return d.ljust(n * self.BLK, b"\0")

    def command(self, idx, arg):
        """Return reply dict for the bridge."""
        self.log.append(("cmd", idx, arg))
        r1 = lambda: {"resp": [self._status()]}
        if idx == 0:
            self.state = self.ST_IDLE
            return {"resp": []}
        if idx == 1:
            self.state = self.ST_READY
            return {"resp": [0xC0FF8080]}          # ready, sector mode
        if idx == 2:
            self.state = self.ST_IDENT
            return {"resp": list(reversed(self.cid))}
        if idx == 3:
            self.rca = arg >> 16
            self.state = self.ST_STBY
            return r1()
        if idx == 7:
            self.state = self.ST_TRAN if (arg >> 16) == self.rca else self.ST_STBY
            return r1()
        if idx == 8:
            return {"resp": [self._status()], "data": self.ext_csd().hex()}
        if idx == 9:
            return {"resp": list(reversed(self.csd))}
        if idx in (13, 16):
            return r1()
        if idx == 23:
            self.block_count = arg & 0xFFFF
            return r1()
        if idx in (17, 18):
            n = 1 if idx == 17 else max(self.block_count, 1)
            self.block_count = 0
            if (arg + n) * self.BLK > self.size:
                return {"error": True}
            return {"resp": [self._status()], "data": self._read(arg, n).hex()}
        if idx in (24, 25):
            n = 1 if idx == 24 else max(self.block_count, 1)
            self.block_count = 0
            if (arg + n) * self.BLK > self.size:
                return {"error": True}
            self._pending_write = arg
            self.state = self.ST_RCV
            return {"resp": [self._status()], "write_len": n * self.BLK}
        return {"error": True}

    def write_data(self, data: bytes):
        blk = self._pending_write
        self._pending_write = None
        self.state = self.ST_TRAN
        if blk is None:
            return {"error": True}
        with open(self.image, "r+b") as f:
            f.seek(blk * self.BLK)
            f.write(data)
        self.log.append(("write", blk, len(data)))
        return {}


# ---------------------------------------------------------------- GPIO
class GPIOPort:
    """Watches outputs (LEDs, chip selects) and drives inputs (buttons)."""

    def __init__(self, inputs=0):
        self.inputs = inputs
        self.out = 0
        self.history = []          # (time, value)
        self.reads = 0             # how often the firmware sampled the inputs
        self._listeners = []       # f(pin, level) on input changes (EXTI etc.)
        self._cv = threading.Condition()

    def listen(self, fn):
        self._listeners.append(fn)

    def on_out(self, value):
        with self._cv:
            self.out = value
            self.history.append((time.monotonic(), value))
            self._cv.notify_all()

    def set_input(self, pin, level):
        old = (self.inputs >> pin) & 1
        if level:
            self.inputs |= 1 << pin
        else:
            self.inputs &= ~(1 << pin)
        if old != bool(level):
            for fn in self._listeners:
                fn(pin, bool(level))

    def sampled(self):
        """Called by the bridge each time the firmware reads the input register."""
        with self._cv:
            self.reads += 1
            self._cv.notify_all()

    def press(self, pin, hold=0.2, active_high=True, timeout=5.0):
        """Push a button: drive the pin for at least `hold` seconds and until
        the firmware has read the input register once (polling firmware) or
        an edge listener (EXTI) has seen it, then release."""
        with self._cv:
            start = self.reads
        self.set_input(pin, active_high)
        t0 = time.monotonic()
        with self._cv:
            while True:
                now = time.monotonic()
                seen = self.reads > start or bool(self._listeners)
                if (now - t0 >= hold and seen) or now - t0 >= timeout:
                    break
                self._cv.wait(0.01)
        self.set_input(pin, not active_high)

    def wait_for(self, pred, timeout=5.0):
        end = time.monotonic() + timeout
        with self._cv:
            while not pred(self):
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cv.wait(left)
        return True

    def toggles(self, pin):
        last, n = 0, 0
        for _, v in self.history:
            b = (v >> pin) & 1
            if last is not None and b != last:
                n += 1
            last = b
        return n
