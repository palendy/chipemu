"""NX2200-EVK virtual board (docs/NX2200-datasheet.md rev 0.7, section 9).

`chipemu run` / `chipemu test` call make_devices(); the emulator forwards the
firmware's TWI0 bus operations and PORT0 pin changes to these objects.
"""
from chipemu.host.devices import GPIOPort, I2CRegisterDevice

LED1_PIN = 5       # DS section 9: LED1 on PORT0 pin 5 (active high)
BUTTON_PIN = 2     # DS section 9: user button on PORT0 pin 2 (high when pressed)
TEMP_ADDR = 0x48   # DS section 9: temperature sensor 7-bit address


class EvkTempSensor(I2CRegisterDevice):
    """The EVK temperature sensor as far as DS section 9 describes it.

    Implemented: register pointer write then read; 0x0F WHO_AM_I = 0xA1;
    0x00/0x01 temperature, MSB first, 1/256 degC.
    Not implemented (DS section 9 names no part number and no other registers):
    configuration, alert, conversion timing. Unknown registers read 0.
    assumed: temperature is a signed 16-bit value, the register pointer
    auto-increments, and no register is writable; DS section 9 states none of these.
    Fault hook: nack_writes=True makes the sensor NACK every data byte.
    """

    WHO_AM_I = 0x0F

    def __init__(self, addr=TEMP_ADDR, temp_c=25.0):
        super().__init__(addr, {self.WHO_AM_I: 0xA1})
        self.nack_writes = False
        self.set_temperature(temp_c)

    def set_temperature(self, temp_c):
        raw = int(round(temp_c * 256)) & 0xFFFF
        self.regs[0x00] = raw >> 8
        self.regs[0x01] = raw & 0xFF

    def on_start(self, read):
        self.log.append(("start", "R" if read else "W"))
        super().on_start(read)

    def on_write(self, byte):
        self.log.append(("write", byte))
        if self.nack_writes:
            return False
        if not self._first:
            return True            # data bytes are accepted and dropped
        return super().on_write(byte)

    def on_read(self):
        v = super().on_read()
        self.log.append(("read", v))
        return v

    def on_stop(self):
        self.log.append(("stop", None))


def make_devices():
    return {
        "TWI0": [EvkTempSensor()],
        "PORT0": GPIOPort(inputs=0),     # button released
    }
