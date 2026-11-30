"""RS3100-EVK virtual board (board/EVK.md rev B).

`eac run` / `eac test` call make_devices(); the emulator forwards the
firmware's I2C0 and SPI0 bus operations and GPIO0 pin changes to these objects.

Part behaviour is modelled from the part datasheets as recalled; neither
datasheet is in this directory, so every part fact below that board/EVK.md
does not state is `assumed:` until someone checks it against the datasheet.
"""
import os
import sys
import time

from eac.host.devices import GPIOPort, I2CDevice, SPINorFlash

# chip.yaml's I2C0 is `model: host` with host_model "rs3100_models:OcI2cMaster".
# Importing it here makes the module available whatever directory eac is run from.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rs3100_models  # noqa: E402,F401

LED_D1, LED_D2, LED_D3, LED_D4 = 0, 1, 2, 3   # EVK.md GPIO0: GPIO0[0..3], high = on
SW2_PIN = 4                                   # EVK.md GPIO0: GPIO0[4], pressed = low, 10 k pull-up
FLASH_CS_PIN = 8                              # EVK.md SPI0/GPIO0: GPIO0[8], low = selected, 10 k pull-up
EEPROM_ADDR = 0x50                            # EVK.md I2C0: U7, A2..A0 = 000
U8_ADDR = 0x51                                # EVK.md I2C0: footprint U8, not populated


class Eeprom24LC256(I2CDevice):
    """Microchip 24LC256, U7 on I2C0 (EVK.md: 32 KB, 2-byte memory address,
    64-byte pages, write cycle up to 5 ms).

    Implemented: byte and page write (data is latched at STOP; the offset
    inside the 64-byte page wraps), random and sequential read, current
    address read, and the self-timed write cycle during which the part does
    not acknowledge its address.
    Not implemented: the WP pin, the 400 kHz / 1 MHz timing limits.
    assumed: page-wrap, latch-at-STOP and no-ACK-while-writing behaviour are
    from the 24LC256 datasheet as recalled (not in this directory). WP is
    taken as tied low (EVK.md does not mention it). A write cycle lasts
    `write_cycle_s` of host time, which the emulator's timers follow.

    Fault hooks: write_cycle_s (0 = instant), nack_data (NACK every data
    byte), corrupt_mask (XORed into every byte stored).
    """

    SIZE = 32768
    PAGE = 64

    def __init__(self, addr=EEPROM_ADDR, write_cycle_s=0.005):
        super().__init__(addr)
        self.mem = bytearray(b"\xff" * self.SIZE)   # erased state
        self.ptr = 0
        self.write_cycle_s = write_cycle_s
        self.nack_data = False
        self.corrupt_mask = 0
        self.writes = 0                # completed write cycles
        self.busy_nacks = 0            # address polls refused during a write cycle
        self._busy_until = 0.0
        self._abytes = 0
        self._acc = 0
        self._buf = []
        self._writing = False

    # the bus asks this before addressing the part (see EvkI2CBus)
    def busy(self):
        return time.monotonic() < self._busy_until

    def on_start(self, read):
        self.log.append(("start", "R" if read else "W"))
        self._writing = not read
        self._abytes, self._acc, self._buf = 0, 0, []

    def on_write(self, byte):
        self.log.append(("write", byte))
        if self._abytes < 2:
            self._acc = (self._acc << 8) | byte
            self._abytes += 1
            if self._abytes == 2:
                self.ptr = self._acc % self.SIZE     # A15 is a don't-care bit
            return True
        if self.nack_data:
            return False
        self._buf.append(byte)
        return True

    def on_read(self):
        b = self.mem[self.ptr]
        self.ptr = (self.ptr + 1) % self.SIZE
        self.log.append(("read", b))
        return b

    def on_stop(self):
        self.log.append(("stop", None))
        if self._writing and self._buf:
            base = self.ptr - self.ptr % self.PAGE
            off = self.ptr % self.PAGE
            for b in self._buf:
                self.mem[base + off] = b ^ self.corrupt_mask
                off = (off + 1) % self.PAGE          # wraps inside the page
            self.ptr = base + off
            self.writes += 1
            self._busy_until = time.monotonic() + self.write_cycle_s
        self._buf = []
        self._writing = False


class EvkI2CBus(dict):
    """I2C0 on the EVK: address -> device. A device in its write cycle does
    not answer its address, so the firmware sees a NACK, as on the board."""

    def __init__(self, devices):
        super().__init__({d.addr: d for d in devices})
        self.addressed = []            # every 7-bit address a START carried

    def get(self, addr, default=None):
        self.addressed.append(addr)
        d = super().get(addr, default)
        if d is not None and getattr(d, "busy", None) and d.busy():
            d.busy_nacks += 1
            return None
        return d


class W25Q128JV(SPINorFlash):
    """Winbond W25Q128JV, U9 on SPI0 (EVK.md: 16 MB, mode 0, JEDEC ID EF 40 18,
    CS# on GPIO0[8]).

    Commands (from the base model): 9F JEDEC ID, 03 read, 06/04 write enable /
    disable, 05 status, 02 page program, 20 sector erase.
    Not implemented: fast read, status registers 2/3, 64 KB and chip erase,
    QSPI, power-down, busy time after program/erase.
    Unlike the base model, the part answers only while CS# is low: bytes
    clocked with CS# high are counted in `unselected_xfers` and read 0xFF.
    assumed: MISO reads 1 while no device drives it (EVK.md shows no pull on
    SPI0_MISO).
    """

    def __init__(self, jedec_id=b"\xEF\x40\x18"):
        super().__init__(jedec_id=jedec_id, size=16 << 20)
        self.unselected_xfers = 0
        self.selects = 0

    def on_cs(self, active):
        if active and not self.selected:
            self.selects += 1
        super().on_cs(active)

    def on_xfer(self, b):
        if not self.selected:
            self.unselected_xfers += 1
            return 0xFF
        return super().on_xfer(b)


class EvkGpio(GPIOPort):
    """GPIO0 on the EVK: LEDs D1..D4 on pins 0..3, SW2 on pin 4, flash CS# on pin 8.

    The emulator reports GPIO0.OUT; pin 8 is wired to the flash CS# here.
    assumed: the firmware enables the pad (GPIO0.OE) for every pin it drives.
    The emulator does not report OE to the board; tests/test_6_rules.py checks
    OE in the register trace and `eac cosim` checks the driven pins.
    """

    def __init__(self, flash):
        super().__init__(inputs=1 << SW2_PIN)        # SW2 released (pull-up)
        self.flash = flash

    def on_out(self, value):
        super().on_out(value)
        self.flash.on_cs(not (value >> FLASH_CS_PIN) & 1)


def make_devices(populate_u8=False):
    flash = W25Q128JV()
    i2c = [Eeprom24LC256(EEPROM_ADDR)]
    if populate_u8:                                  # not the shipped board: test variant
        i2c.append(Eeprom24LC256(U8_ADDR))
    return {
        "I2C0": EvkI2CBus(i2c),
        "SPI0": flash,
        "GPIO0": EvkGpio(flash),
    }
