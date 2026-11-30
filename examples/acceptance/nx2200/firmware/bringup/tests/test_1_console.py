"""Step 1: reset, vector fetch and UART0 console. Banner carries SYSCON.CHIPID."""
from chipemu.host import Emulator


def test_boot_banner_with_chipid(project):
    with Emulator(project.chip, firmware=project.p("firmware"), devices=project.devices(),
                  build_dir=project.build_dir) as emu:
        emu.uart.expect(r"NX2200 bring-up\r\n", timeout=10)
        m = emu.uart.expect(r"CHIPID=0x([0-9A-F]{8})\r\n", timeout=5)
        # datasheet rev 0.7 section 4: CHIPID reset value 0x2200_0001
        assert m.group(1) == b"22000001", f"CHIPID on console is {m.group(1)!r}"
        print("    console: " + " | ".join(emu.uart.text.split("\r\n")[1:3]))
