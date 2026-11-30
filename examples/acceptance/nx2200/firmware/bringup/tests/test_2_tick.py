"""Step 2: TICK interrupt (IRQn 11) blinks LED1 (PORT0 pin 5)."""
from chipemu.host import Emulator

LED1 = 5


def test_tick_irq_blinks_led1(project):
    devs = project.devices()
    port = devs["PORT0"]
    with Emulator(project.chip, firmware=project.p("firmware"), devices=devs,
                  build_dir=project.build_dir) as emu:
        emu.uart.expect(r"TICK started", timeout=10)
        # `ticks` is incremented only in TICK_IRQHandler, so these lines prove
        # the interrupt was delivered and acknowledged (TF cleared) repeatedly.
        for n in range(1, 7):
            emu.uart.expect(rf"tick={n} LED1={n % 2}\r\n", timeout=5)
        assert port.wait_for(lambda p: p.toggles(LED1) >= 6, timeout=5), \
            f"LED1 toggled {port.toggles(LED1)} times, expected >= 6"

    hist = list(port.history)
    levels = [(v >> LED1) & 1 for _, v in hist]
    assert levels[:6] == [1, 0, 1, 0, 1, 0], f"LED1 sequence {levels[:6]}"
    assert all(v & ~(1 << LED1) == 0 for _, v in hist), "a pin other than LED1 changed"
    # rate: firmware programs 10 toggles/s (100 ms). Loose bounds catch a timer
    # clock that is off by a large factor without depending on host load.
    span = hist[5][0] - hist[0][0]
    assert 0.25 < span < 2.0, f"5 LED1 periods took {span:.2f}s, expected about 0.5s"
    print(f"    LED1 toggles={port.toggles(LED1)} first six={levels[:6]} "
          f"5 periods={span:.2f}s (programmed 0.50s)")
