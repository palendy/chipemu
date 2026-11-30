"""Host-side peripheral model for the RS3100: the OpenCores I2C master as the
RTL in rtl/ip/i2c behaves at its registers (chip.yaml I2C0, `model: host`).

The built-in `i2c` model could not express three things the RTL does and
`eac cosim` showed or the firmware rules need:
  - SR.RXACK after a read command is the acknowledge bit the master sent
    (i2c_master_byte_ctrl.v:484), and any START/STOP clears it
    (i2c_master_bit_ctrl.v:720; i2c_master_byte_ctrl.v:264,273);
  - CR is ignored while CTR.EN = 0 (i2c_master_top.v:213);
  - a command takes time: SR.TIP (rd | wr, i2c_master_top.v:297) and SR.BUSY
    are seen set before the result is there.

Timing is not modelled in clocks. A command's bus operations run at the CR
write; the result (RXACK, RXR, BUSY, IF) appears after SR has been read once
while the command is "in progress". Firmware that does not poll SR therefore
reads stale values, as it would on silicon.

Not modelled (read 0 / no effect): slave mode (CTR.SLAVE_EN, SLADR match,
SR.SLAVE_*, CR.SL_CONT), arbitration loss (SR.AL), clock stretching, the
prescaler value (PRERLO/PRERHI are stored only).
"""
from eac.host.models import HostPeripheral

# register index = byte offset / 4 (rtl/rs3100_periph.v:121 .wb_adr_i(wb_adr[4:2]))
R_PRERLO, R_PRERHI, R_CTR, R_TXR_RXR, R_CR_SR, R_TXR_DBG, R_CR_DBG, R_SLADR = range(8)

CTR_EN, CTR_IEN = 0x80, 0x40                                  # i2c_master_top.v:237-238
CR_STA, CR_STO, CR_RD, CR_WR, CR_ACK, CR_IACK = 0x80, 0x40, 0x20, 0x10, 0x08, 0x01   # :228-234
SR_RXACK, SR_BUSY, SR_TIP, SR_IF = 0x80, 0x40, 0x02, 0x01     # :318-325


class OcI2cMaster(HostPeripheral):
    def reset(self):
        super().reset()
        self.prer = 0xFFFF          # i2c_master_top.v:182
        self.ctr = 0                # :183
        self.txr = 0                # :184
        self.rxr = 0                # i2c_master_byte_ctrl.v:213
        self.sladr = 0x7E           # i2c_master_top.v:185,82
        self.rxack = 0
        self.busy = 0
        self.tip = 0
        self.irq_flag = 0
        self.cr = 0                 # command bits still pending (CR_DBG)
        self.pending = None         # result of the command in progress
        self.warnings = []

    # ---- helpers
    def _warn(self, text):
        self.warnings.append(text)
        print(f"[eac] {self.name} !! {text}")

    def _bus(self, op, **kw):
        """One bus operation on the board devices, through the bridge so that
        `eac test --record` sees it like an operation of the built-in model."""
        bridge = getattr(self.ctx._notify, "__self__", None)
        req = dict(kw, bus=self.name, op=op)
        if bridge is not None and hasattr(bridge, "handle"):
            return bridge.handle(req)
        raise RuntimeError("OcI2cMaster needs the eac bridge to reach the board devices")

    def _finish(self):
        if self.pending is not None:
            for k, v in self.pending.items():
                setattr(self, k, v)
            self.pending = None
            self.tip = 0
            self.cr = 0             # i2c_master_top.v:219-220 command bits clear when done
            self.irq_flag = 1       # :299 irq_flag set by done

    def _sr(self):
        return (self.rxack * SR_RXACK) | (self.busy * SR_BUSY) | (self.tip * SR_TIP) | \
               (self.irq_flag * SR_IF)

    def _command(self, v):
        if not self.ctr & CTR_EN:   # i2c_master_top.v:213
            self._warn(f"CR <- 0x{v:02x} ignored: CTR.EN is 0")
            return
        if self.pending is not None:
            self._warn(f"CR <- 0x{v:02x} written while the previous command is in progress "
                       "(SR.TIP / SR.BUSY not polled)")
            self._finish()
        if v & CR_IACK:             # i2c_master_top.v:299-300
            self.irq_flag = 0
        sta, sto, rd, wr = (bool(v & m) for m in (CR_STA, CR_STO, CR_RD, CR_WR))
        if not (rd or wr or sto):   # i2c_master_byte_ctrl.v:199 go = (read | write | stop)
            return
        self.cr = v & 0xF8
        res = {"rxack": self.rxack, "busy": self.busy, "rxr": self.rxr}
        if rd or wr:
            self.tip = 1            # i2c_master_top.v:297
            if sta:
                # START, then the byte in TXR as address (i2c_master_byte_ctrl.v:308-312,417-431)
                self.rxack = 0      # START condition resets the byte controller (bit_ctrl.v:720)
                self.busy = 1       # i2c_master_bit_ctrl.v:338
                res["busy"] = 1
                if rd and not wr:
                    self._warn("STA|RD: a START followed by a read has no address byte; not modelled")
                r = self._bus("start", addr=self.txr >> 1, read=bool(self.txr & 1))
                res["rxack"] = 0 if r.get("ack") else 1
            elif wr:
                r = self._bus("write", data=self.txr)
                res["rxack"] = 0 if r.get("ack") else 1
            if rd and not (sta and wr):
                r = self._bus("read")
                res["rxr"] = r.get("data", 0xFF) & 0xFF
                # the acknowledge bit the master itself drives (i2c_master_byte_ctrl.v:463,484)
                res["rxack"] = 1 if v & CR_ACK else 0
        if sto:
            self._bus("stop")
            res["busy"] = 0         # i2c_master_bit_ctrl.v:338
            res["rxack"] = 0        # STOP condition resets the byte controller (bit_ctrl.v:720)
        self.pending = res

    # ---- bridge entry points (8-bit registers on bits [7:0], rtl/rs3100_periph.v:88,121)
    def bridge_read(self, off, size):
        with self.lock:
            if off & 3 or off >= 0x20:
                self.ctx.unmodelled(self.name, "R", off)
                return 0
            n = off >> 2
            if n == R_CR_SR:
                v = self._sr()
                self._finish()      # the result is visible from the next read on
                return v
            if n == R_TXR_RXR:
                if self.pending is not None and self.tip:
                    self._warn("RXR read while SR.TIP is 1: the byte is not there yet")
                return self.rxr
            return {R_PRERLO: self.prer & 0xFF, R_PRERHI: self.prer >> 8, R_CTR: self.ctr,
                    R_TXR_DBG: self.txr, R_CR_DBG: self.cr, R_SLADR: self.sladr}[n]

    def bridge_write(self, off, value, size):
        with self.lock:
            if off & 3 or off >= 0x20:
                self.ctx.unmodelled(self.name, "W", off)
                return
            n, v = off >> 2, value & 0xFF
            if n == R_PRERLO:
                self.prer = (self.prer & 0xFF00) | v
            elif n == R_PRERHI:
                self.prer = (self.prer & 0x00FF) | (v << 8)
            elif n == R_CTR:
                self.ctr = v
            elif n == R_TXR_RXR:
                self.txr = v
            elif n == R_CR_SR:
                self._command(v)
            elif n == R_SLADR:
                self.sladr = v & 0x7F
            # R_TXR_DBG, R_CR_DBG: read-only (i2c_master_top.v:196-203)

    def irq_lines(self):
        return 1 if (self.irq_flag and self.ctr & CTR_IEN) else 0   # i2c_master_top.v:315
