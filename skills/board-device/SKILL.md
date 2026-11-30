---
name: board-device
description: "Write a host-side Python model of a board component (I2C sensor, PMIC, EEPROM, SPI NOR/NAND, eMMC, codec, GPIO-driven part) from its datasheet, for chipemu's bridge. Use for /board-device or when firmware talks to a part on the board."
disable-model-invocation: true
---

# Board device

The firmware's driver is under test; the device model is the reference. Model it from the part's datasheet, never from the driver's code.

1. Bus and addressing: I2C 7-bit address (and the pin straps that change it), SPI chip select and mode, eMMC/SD, GPIO pins.
2. Base class from `chipemu/host/devices.py`: `I2CDevice` (`on_start`, `on_write`→ACK, `on_read`, `on_stop`), `I2CRegisterDevice` for register-pointer parts, `SPIDevice` (`on_cs`, `on_xfer`), `EMMC` for block devices, `GPIOPort` for pins. Subclass; keep state in plain attributes tests can assert on.
3. Implement what the firmware can observe: ID registers, reset values, command set, status/busy bits (a busy bit that firmware polls should be set for at least one read after a long command), write-protect, error responses. List datasheet commands you did not implement.
4. Fault hooks: a flag or method to NACK, return a CRC error, stay busy, or corrupt data, so tests can exercise error paths.
5. Wire it in the project's `devices.py` under the peripheral name (`"I2C0": [MySensor(0x48)]`).
6. A host test per behaviour that matters, asserting on device state and console output.

**Output:** the class, coverage vs datasheet, and test output.
