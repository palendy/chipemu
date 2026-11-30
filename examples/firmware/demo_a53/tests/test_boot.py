"""Host-side tests: boot the firmware on the emulated DA5300 and check it."""
import os

from chipemu.host import Emulator


def test_selftest_and_shell(project):
    devs = project.devices()
    with Emulator(project.chip, firmware=project.p("firmware"), devices=devs,
                  build_dir=project.build_dir) as emu:
        emu.uart.expect(r"== chipemu demo firmware on demo_a53", timeout=10)
        emu.uart.expect(r"chipid=0x44A50001")
        emu.uart.expect(r"ALL TESTS PASSED", timeout=20)

        # the board's devices saw real traffic
        assert devs["GPIO0"].toggles(3) >= 6, "LED on pin 3 should blink from the timer IRQ"
        assert bytes(devs["I2C0"][0].mem[0x10:0x14]) == b"\xC0\xFF\xEE\x42"
        assert open(os.path.join(project.dir, "build/emmc.img"), "rb").read(3 * 512)[1024:1028] == b"\x00\x00\x00\xA5"

        # talk to the firmware shell over the UART
        emu.uart.expect(r"> ")
        emu.uart.write("id\r")
        emu.uart.expect(r"chipid=0x44A50001")
        emu.uart.write("ticks\r")
        emu.uart.expect(r"ticks=\d+")
