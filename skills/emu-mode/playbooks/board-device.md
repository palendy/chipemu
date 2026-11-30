### Board device

**You own the device model's fidelity to its datasheet.** Run **board-device** and stay in the lead.

1. Name the part, its bus, address/chip-select, and the datasheet revision.
2. Run the **board-device** skill: command set, register map, reset state, timing the firmware can observe (busy flags, ready bits), error behaviour.
3. Wire it in `devices.py`. Write a host test that drives the firmware's driver for it and asserts on the device's state, not only on console text.
4. Add fault cases the firmware should survive (NACK, timeout, CRC error, write-protect) as separate tests.

**Reply:** model coverage (commands implemented vs datasheet), test output, unsupported commands.
