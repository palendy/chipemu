"""Step 4: I2C address 0x51 (footprint U8, not populated) does not answer."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from helpers import boot

LINE = r"I2C 0x51 (\S+)\r\n"


def test_0x51_does_not_answer(project):
    devs = project.devices()
    bus = devs["I2C0"]
    assert 0x51 not in bus
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(1) == b"NACK", f"firmware printed {m.group(0)!r}"
    assert 0x51 in bus.addressed, f"0x51 was never put on the bus: {sorted(set(bus.addressed))}"
    assert set(bus.addressed) == {0x50, 0x51}, f"unexpected addresses {sorted(set(bus.addressed))}"
    print(f"    console: {m.group(0).decode().strip()}  addresses on the bus: "
          f"{[hex(a) for a in sorted(set(bus.addressed))]}")


def test_a_fitted_u8_is_detected(project):
    """Guard against a pass by constant: with a part at 0x51 the firmware must say ACK."""
    sys.path.insert(0, project.dir)
    from devices import Eeprom24LC256
    devs = project.devices()
    u8 = Eeprom24LC256(0x51)
    devs["I2C0"][0x51] = u8
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(1) == b"ACK", f"firmware printed {m.group(0)!r}"
    assert u8.log == [("start", "W"), ("stop", None)], f"U8 saw {u8.log}"
    print(f"    console: {m.group(0).decode().strip()}  U8 saw {u8.log}")
