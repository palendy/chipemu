"""Step 2: the TIMER0 interrupt (IRQ0) blinks LED D1 (GPIO0[0])."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from helpers import boot

LED_D1 = 0


def test_timer0_irq_blinks_d1(project):
    devs = project.devices()
    port = devs["GPIO0"]
    with boot(project, devs) as emu:
        emu.uart.expect(r"TIMER0 20ms\r\n", timeout=20)
        # tick and D1 are written only in TIMER0_IRQHandler, so these lines show the
        # interrupt was delivered and cleared (INTCLR) again and again.
        for n in range(1, 7):
            emu.uart.expect(rf"tick={n} D1={n % 2}\r\n", timeout=5)
        assert port.wait_for(lambda p: p.toggles(LED_D1) >= 6, timeout=5), \
            f"D1 toggled {port.toggles(LED_D1)} times, expected >= 6"

    edges, last = [], 0
    for t, v in port.history:
        b = (v >> LED_D1) & 1
        if b != last:
            edges.append((t, b))
            last = b
    assert [b for _, b in edges[:6]] == [1, 0, 1, 0, 1, 0], f"D1 sequence {edges[:6]}"
    others = {v & 0xF & ~(1 << LED_D1) for _, v in port.history}
    assert others == {0}, "an LED other than D1 changed"
    # 20 ms per toggle is programmed. Loose bounds: catches a timer clock or
    # prescaler that is off by a large factor without depending on host load.
    # The span is host time: QEMU follows it (0.100 s measured), Renode's virtual
    # time runs ahead of it (0.051 s measured), hence the low bound of 0.02 s.
    # The exact period is checked in test_6 (register values) and in `eac cosim`.
    span = edges[5][0] - edges[0][0]
    assert 0.02 < span < 0.5, f"5 D1 periods took {span:.3f}s, expected about 0.100s"
    print(f"    D1 toggles={port.toggles(LED_D1)} first six={[b for _, b in edges[:6]]} "
          f"5 periods={span:.3f}s (programmed 0.100s)")
