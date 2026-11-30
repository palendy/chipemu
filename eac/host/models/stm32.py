"""Host models for ST STM32 IP that behaviour roles cannot express.

Register names and offsets come from the chip description (the SVD); bit
positions below are from RM0090 (STM32F405/407 reference manual), I2C and
EXTI chapters, and are the same on every STM32 with the "v1" I2C block
(F1, F2, F4, L1).
"""
from __future__ import annotations

from . import HostPeripheral, register

# I2C v1 bits (RM0090 27.6)
CR1_PE, CR1_START, CR1_STOP, CR1_ACK, CR1_POS, CR1_SWRST = 1 << 0, 1 << 8, 1 << 9, 1 << 10, 1 << 11, 1 << 15
CR2_ITERREN, CR2_ITEVTEN, CR2_ITBUFEN = 1 << 8, 1 << 9, 1 << 10
SR1_SB, SR1_ADDR, SR1_BTF, SR1_ADD10, SR1_STOPF = 1 << 0, 1 << 1, 1 << 2, 1 << 3, 1 << 4
SR1_RXNE, SR1_TXE, SR1_BERR, SR1_ARLO, SR1_AF, SR1_OVR = 1 << 6, 1 << 7, 1 << 8, 1 << 9, 1 << 10, 1 << 11
SR1_ERRORS = SR1_BERR | SR1_ARLO | SR1_AF | SR1_OVR
SR2_MSL, SR2_BUSY, SR2_TRA = 1 << 0, 1 << 1, 1 << 2


@register("stm32_i2c_v1")
class Stm32I2cV1(HostPeripheral):
    """STM32 I2C v1 master (7- and 10-bit addressing) talking to the board's
    I2C devices (same objects as for the built-in i2c model).

    Modelled: START/repeated START, address phase with ADD10, ACK/NACK (AF),
    ADDR cleared by SR1-then-SR2 read, TXE/BTF on transmit, a two-byte
    receive pipeline (DR + shift register) so RXNE/BTF and the ACK/POS rules
    of RM0090 27.3.3 hold, STOP, SWRST, event and error interrupt lines.
    Not modelled: slave mode, SMBus/PEC, clock stretching timing, arbitration
    loss, DMA requests. Transfers complete instantly.
    """

    def reset(self):
        super().reset()
        self.phase = "idle"          # idle | start | addr10 | tx | rx
        self.dev = None
        self.read = False
        self.addr10_hi = None        # header bits of the last 10-bit address
        self.addr10 = None
        self.rx = []                 # bytes received but not yet read from DR
        self.rx_count = 0            # bytes fetched since ADDR was cleared
        self.rx_last = False         # NACK sent: no more bytes will arrive
        self.sr1_read = False

    # ---- bus helpers
    def _devices(self):
        d = self.ctx.devices.get(self.name) or {}
        if isinstance(d, list):
            d = {x.addr: x for x in d}
        return d if isinstance(d, dict) else {getattr(d, "addr", None): d}

    def _start_target(self, addr, read):
        dev = self._devices().get(addr)
        self.dev, self.read = dev, read
        if dev is None:
            return False
        dev.on_start(read)
        return True

    def _fetch(self):
        """Receive bytes into DR/shift register while the slave keeps sending."""
        while len(self.rx) < 2 and not self.rx_last and self.dev is not None:
            ack = bool(self.regs["CR1"] & CR1_ACK)
            if self.regs["CR1"] & CR1_POS and self.rx_count == 0:
                ack = True           # POS: ACK bit applies to the next byte
            self.rx.append(self.dev.on_read() & 0xFF)
            self.rx_count += 1
            if not ack:
                self.rx_last = True

    def _status(self):
        sr1 = self.regs["SR1"] & (SR1_SB | SR1_ADDR | SR1_ADD10 | SR1_STOPF | SR1_ERRORS)
        if self.phase == "tx":
            sr1 |= SR1_TXE | (self.regs["SR1"] & SR1_BTF)
        elif self.phase == "rx" and not sr1 & SR1_ADDR:
            if self.rx:
                sr1 |= SR1_RXNE
            if len(self.rx) >= 2:
                sr1 |= SR1_BTF
        self.regs["SR1"] = sr1
        return sr1

    def _stop(self):
        if self.dev is not None:
            self.dev.on_stop()
        self.dev = None
        # bytes already in DR / the shift register can still be read after STOP
        if not (self.phase == "rx" and self.rx):
            self.phase = "idle"
            self.rx = []
        self.rx_last = False
        self.regs["SR1"] &= SR1_ERRORS
        self.regs["SR2"] &= ~(SR2_MSL | SR2_BUSY | SR2_TRA)

    # ---- register hooks
    def on_read(self, name):
        if name == "SR1":
            self.sr1_read = True
            return self._status()
        if name == "SR2":
            v = self.regs["SR2"]
            if self.sr1_read and self.regs["SR1"] & SR1_ADDR:
                self.regs["SR1"] &= ~SR1_ADDR          # ADDR cleared by SR1, SR2 read
                if self.phase == "rx":
                    self.rx_count = 0
                    self._fetch()
            self.sr1_read = False
            return v
        self.sr1_read = False
        if name == "DR":
            if self.phase == "rx" and self.rx:
                b = self.rx.pop(0)
                self._fetch()                           # no-op once stopped
                if self.dev is None and not self.rx:
                    self.phase = "idle"
                self.regs["DR"] = b
                return b
            return self.regs["DR"]
        return None

    def on_write(self, name, value, old):
        self.sr1_read = False
        if name == "CR1":
            if value & CR1_SWRST:
                self.reset()
                self.regs["CR1"] = CR1_SWRST
                return
            self.regs["CR1"] = value & ~(CR1_START | CR1_STOP)
            if value & CR1_START and value & CR1_PE:
                self.regs["SR1"] = (self.regs["SR1"] & SR1_ERRORS) | SR1_SB
                self.regs["SR2"] |= SR2_MSL | SR2_BUSY
                self.phase = "start"
                self.rx, self.rx_last = [], False
            if value & CR1_STOP:
                self._stop()
            return
        if name == "SR1":                               # rc_w0 error flags
            self.regs["SR1"] &= ~(~value & SR1_ERRORS)
            return
        if name == "DR":
            b = value & 0xFF
            self.regs["DR"] = b
            if self.phase == "start":
                self.regs["SR1"] &= ~SR1_SB
                if (b & 0xF8) == 0xF0:                  # 10-bit header 11110xx R/W
                    hi = (b >> 1) & 3
                    if b & 1 and self.addr10 is not None and (self.addr10 >> 8) == hi:
                        self._address(self.addr10, True)
                    else:
                        self.addr10_hi = hi
                        self.phase = "addr10"
                        self.regs["SR1"] |= SR1_ADD10
                    return
                self._address(b >> 1, bool(b & 1))
                return
            if self.phase == "addr10":
                self.regs["SR1"] &= ~SR1_ADD10
                self.addr10 = (self.addr10_hi << 8) | b
                self._address(self.addr10, False)
                return
            if self.phase == "tx" and self.dev is not None:
                if self.dev.on_write(b):
                    self.regs["SR1"] |= SR1_BTF
                else:
                    self.regs["SR1"] |= SR1_AF
            return
        self.store(name, value)

    def _address(self, addr, read):
        if self._start_target(addr, read):
            self.regs["SR1"] |= SR1_ADDR
            self.phase = "rx" if read else "tx"
            if read:
                self.regs["SR2"] &= ~SR2_TRA
            else:
                self.regs["SR2"] |= SR2_TRA
            self.regs["SR1"] &= ~SR1_BTF
        else:
            self.regs["SR1"] |= SR1_AF                  # address not acknowledged
            self.phase = "idle"

    def irq_lines(self):
        sr1 = self._status()
        cr2 = self.regs["CR2"]
        ev = False
        if cr2 & CR2_ITEVTEN:
            ev = bool(sr1 & (SR1_SB | SR1_ADDR | SR1_ADD10 | SR1_STOPF | SR1_BTF))
            if cr2 & CR2_ITBUFEN and sr1 & (SR1_TXE | SR1_RXNE):
                ev = True
        er = bool(cr2 & CR2_ITERREN and sr1 & SR1_ERRORS)
        return int(ev) | (int(er) << 1)



@register("stm32_exti")
class Stm32Exti(HostPeripheral):
    """STM32 EXTI lines 0..15 fed by the board's GPIO ports.

    A pin change on the PC (GPIOPort.set_input / press) is routed to line
    <pin> if SYSCFG_EXTICRx selects that port, edge-checked against RTSR /
    FTSR, latched in PR, and raised on the NVIC line of its group
    (EXTI0..4, EXTI9_5, EXTI15_10) while IMR is set. PR is write-1-to-clear,
    SWIER writes set PR (RM0090 12.3). Lines 16..22 (PVD, RTC, USB wakeup)
    are not wired.
    """

    GROUPS = [1 << 0, 1 << 1, 1 << 2, 1 << 3, 1 << 4, 0x3E0, 0xFC00]

    def reset(self):
        super().reset()
        self._attached = False

    def _attach(self):
        if self._attached:
            return
        self._attached = True
        for dname, dev in self.ctx.devices.items():
            if len(dname) == 5 and dname.startswith("GPIO") and hasattr(dev, "listen"):
                port = ord(dname[4]) - ord("A")
                dev.listen(lambda pin, level, port=port: self.on_pin(port, pin, level))

    def on_pin(self, port, pin, level):
        with self.lock:
            if pin > 15:
                return
            syscfg = self.ctx.hosts.get("SYSCFG")
            sel = 0
            if syscfg is not None:
                cr = syscfg.regs.get(f"EXTICR{pin // 4 + 1}", 0)
                sel = (cr >> ((pin % 4) * 4)) & 0xF
            if sel != port:
                return
            bit = 1 << pin
            edge = self.regs["RTSR"] if level else self.regs["FTSR"]
            if not edge & bit:
                return
            before = self.irq_lines()
            self.regs["PR"] |= bit
            changed = self.irq_lines() != before
        if changed:
            self.notify()

    def on_write(self, name, value, old):
        self._attach()
        if name == "PR":
            self.regs["PR"] &= ~value
        elif name == "SWIER":
            self.regs["SWIER"] = value
            self.regs["PR"] |= value & self.regs["IMR"]
        else:
            self.store(name, value)

    def irq_lines(self):
        self._attach()
        pend = self.regs["PR"] & self.regs["IMR"]
        return sum(1 << i for i, g in enumerate(self.GROUPS) if pend & g)
