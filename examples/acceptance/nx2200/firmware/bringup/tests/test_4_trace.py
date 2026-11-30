"""Unknown is loud: the firmware must not touch anything the model does not cover.

Runs with the register trace on, saves it as evidence, and checks that no
access hit an unmodelled offset. Also checks two writes the board model
cannot observe (LED1 pin direction, TICK control)."""
import os
import re

from chipemu.host import Emulator


def test_no_unmodelled_access_and_setup_writes(project):
    with Emulator(project.chip, firmware=project.p("firmware"), devices=project.devices(),
                  build_dir=project.build_dir, trace=True) as emu:
        emu.uart.expect(r"TEMP WHO_AM_I=0xA1 OK", timeout=10)
        emu.uart.expect(r"tick=3 ", timeout=5)
    trace = [ln for ln in emu.stderr_lines if ln.startswith("[chipemu]")]
    log = os.path.join(project.dir, "evidence", "trace.log")
    os.makedirs(os.path.dirname(log), exist_ok=True)
    with open(log, "w") as f:
        f.write("\n".join(emu.stderr_lines) + "\n")

    assert len(trace) > 50, f"trace looks empty ({len(trace)} lines)"
    bad = [ln for ln in emu.stderr_lines if "unmodelled" in ln or "no host model" in ln]
    assert not bad, "unmodelled accesses:\n" + "\n".join(bad[:10])

    def wrote(periph, reg, value):
        rx = re.compile(rf"\[chipemu\] {periph} W {reg}\s+<- 0x{value:08x}$")
        return any(rx.search(ln) for ln in trace)

    assert wrote("PORT0", "DIR", 1 << 5), "LED1 pin 5 was never set as output (DIR)"
    assert wrote("TICK", "LOAD", 3_200_000), "TICK.LOAD is not PCLK/10 = 3200000"
    assert wrote("TICK", "CTRL", 0x3), "TICK.CTRL is not RUN|IE"
    assert wrote("UART0", "BAUD", 32_000_000 // 115200), "UART0.BAUD is not PCLK/115200"
    print(f"    {len(trace)} register accesses traced, 0 unmodelled; trace: {log}")
