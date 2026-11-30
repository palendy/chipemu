"""Step 3: I2C0 writes 4 bytes to the 24LC256 at 0x50 and reads them back."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from helpers import boot

PATTERN = bytes([0xA5, 0x5A, 0xC3, 0x3C])
OFFSET = 0x0100
LINE = r"EEPROM (\S+)( OK| MISMATCH)?\r\n"


def test_write_4_bytes_and_read_back(project):
    devs = project.devices()
    ee = devs["I2C0"][0x50]
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(0) == b"EEPROM A55AC33C OK\r\n", f"firmware printed {m.group(0)!r}"
    # device state, not just a console string
    assert bytes(ee.mem[OFFSET:OFFSET + 4]) == PATTERN, ee.mem[OFFSET:OFFSET + 4].hex()
    assert ee.mem[OFFSET - 1] == 0xFF and ee.mem[OFFSET + 4] == 0xFF, "a neighbouring byte changed"
    assert ee.writes == 1, f"{ee.writes} write cycles"
    # the bus sequence the part saw
    write_seq = [("start", "W"), ("write", 0x01), ("write", 0x00)] + \
                [("write", b) for b in PATTERN] + [("stop", None)]
    read_seq = [("start", "W"), ("write", 0x01), ("write", 0x00), ("start", "R")] + \
               [("read", b) for b in PATTERN] + [("stop", None)]
    assert ee.log[:len(write_seq)] == write_seq, f"write sequence: {ee.log[:len(write_seq)]}"
    assert ee.log[-len(read_seq):] == read_seq, f"read sequence: {ee.log[-len(read_seq):]}"
    # the firmware waited out the write cycle by polling the address
    assert ee.busy_nacks >= 1, "the read-back did not wait for the write cycle"
    print(f"    console: {m.group(0).decode().strip()}  mem[0x{OFFSET:04x}..]={PATTERN.hex()} "
          f"write cycles={ee.writes} address polls refused={ee.busy_nacks}")


def test_read_back_comes_from_the_device(project):
    """Guard against a pass by constant: a part that stores a flipped bit must show up."""
    devs = project.devices()
    ee = devs["I2C0"][0x50]
    ee.corrupt_mask = 0x01
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(0) == b"EEPROM A45BC23D MISMATCH\r\n", f"firmware printed {m.group(0)!r}"
    print(f"    console: {m.group(0).decode().strip()}")


def test_missing_eeprom_is_reported(project):
    devs = project.devices()
    del devs["I2C0"][0x50]
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(0) == b"EEPROM NACK\r\n", f"firmware printed {m.group(0)!r}"
    print(f"    console: {m.group(0).decode().strip()}")
