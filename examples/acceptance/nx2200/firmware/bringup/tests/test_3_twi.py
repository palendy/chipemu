"""Step 3: TWI0 reads WHO_AM_I (0x0F) of the temperature sensor at 0x48."""
from chipemu.host import Emulator
from chipemu.host.devices import GPIOPort


def test_whoami_over_twi0(project):
    devs = project.devices()
    sensor = devs["TWI0"][0]
    with Emulator(project.chip, firmware=project.p("firmware"), devices=devs,
                  build_dir=project.build_dir) as emu:
        m = emu.uart.expect(r"TEMP (WHO_AM_I=0x([0-9A-F]{2}) OK|NACK|TIMEOUT)\r\n", timeout=10)
        assert m.group(2) == b"A1", f"firmware printed {m.group(0)!r}"
    # the sensor model saw the real bus sequence, not just a console string
    assert sensor.log == [("start", "W"), ("write", 0x0F), ("start", "R"),
                          ("read", 0xA1), ("stop", None)], f"bus log: {sensor.log}"
    print(f"    console: {m.group(0).decode().strip()}  bus: {sensor.log}")


def test_whoami_value_comes_from_the_sensor(project):
    """Guard against a pass by constant: a different ID must show up as different."""
    devs = project.devices()
    devs["TWI0"][0].regs[0x0F] = 0x5C
    with Emulator(project.chip, firmware=project.p("firmware"), devices=devs,
                  build_dir=project.build_dir) as emu:
        m = emu.uart.expect(r"TEMP WHO_AM_I=0x([0-9A-F]{2}) (OK|UNEXPECTED)\r\n", timeout=10)
        assert (m.group(1), m.group(2)) == (b"5C", b"UNEXPECTED"), m.group(0)
    print(f"    console: {m.group(0).decode().strip()}")


def test_missing_sensor_is_a_nack(project):
    """No device at 0x48: the address phase is not acknowledged."""
    with Emulator(project.chip, firmware=project.p("firmware"),
                  devices={"PORT0": GPIOPort()}, build_dir=project.build_dir) as emu:
        m = emu.uart.expect(r"TEMP (WHO_AM_I=\S+ \S+|NACK|TIMEOUT)\r\n", timeout=10)
        assert m.group(1) == b"NACK", f"firmware printed {m.group(0)!r}"
    print(f"    console: {m.group(0).decode().strip()}")
