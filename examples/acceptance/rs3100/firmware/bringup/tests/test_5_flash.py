"""Step 5: SPI0 reads the JEDEC ID of the W25Q128JV, chip select on GPIO0[8]."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from helpers import boot

LINE = r"JEDEC (\S+)( OK| UNEXPECTED)?\r\n"


def test_jedec_id(project):
    devs = project.devices()
    flash = devs["SPI0"]
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(0) == b"JEDEC EF4018 OK\r\n", f"firmware printed {m.group(0)!r}"
    assert flash.log == [("cmd", 0x9F)], f"flash commands: {flash.log}"
    assert flash.selects == 1 and not flash.selected, "CS# was not driven low once and released"
    assert flash.unselected_xfers == 0, f"{flash.unselected_xfers} byte(s) clocked with CS# high"
    print(f"    console: {m.group(0).decode().strip()}  commands={flash.log} "
          f"CS# low {flash.selects}x, bytes with CS# high={flash.unselected_xfers}")


def test_id_comes_from_the_flash(project):
    """Guard against a pass by constant: another part's ID must show up as different."""
    devs = project.devices()
    devs["SPI0"].jedec = bytes([0xC2, 0x20, 0x18])
    with boot(project, devs) as emu:
        m = emu.uart.expect(LINE, timeout=20)
    assert m.group(0) == b"JEDEC C22018 UNEXPECTED\r\n", f"firmware printed {m.group(0)!r}"
    print(f"    console: {m.group(0).decode().strip()}")
