"""ONESHOT=1 (bound as periodic: "!CTRL.ONESHOT"): exactly one TF event."""
import os, subprocess, time
from chipemu.host import Emulator


def test_oneshot_fires_once(project):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    subprocess.check_call(["make", "-s", "OUT=build/oneshot", "CFLAGS_EXTRA=-DONESHOT_TEST"],
                          cwd=root)
    fw = os.path.join(root, "build", "oneshot", "fw.elf")
    with Emulator(project.chip, firmware=fw, devices=project.devices(),
                  build_dir=project.build_dir) as emu:
        emu.uart.expect(r"tick=1 LED1=1", timeout=10)
        time.sleep(1.0)                     # 10 periods of 100 ms
        out = emu.uart.text
        assert "tick=2" not in out, out
        print("    one-shot: tick=1 only after 1 s")
