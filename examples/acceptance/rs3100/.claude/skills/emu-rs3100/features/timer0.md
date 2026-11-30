# TIMER0 (0x4000_1000, IRQ0, `rtl/rs3100_timer.v`)

- **What:** 32-bit down counter. LOAD 0x00, VALUE 0x04 (RO), CTRL 0x08 (EN 0, IE 1, PERIODIC 2, PRESC 15:8), INTCLR 0x0C (any write clears), RIS 0x10, MIS 0x14.
- **Model:** `timer`, `ip/rs3100_timer.yaml`. `periodic: CTRL.PERIODIC` (1 = reload, not inverted), `oneshot_clears_enable: true`, `prescale: CTRL.PRESC`, `clears: INTCLR -> RIS.INT`, `mirrors: MIS.INT = RIS.INT & CTRL.IE`. IRQ = RIS & IE, level.
- **Period:** (LOAD+1) * (PRESC+1) clocks of 50 MHz (`rs3100_timer.v:39-48`).
- **Firmware use:** `timer_start()`: LOAD=19999, CTRL=PRESC 49 | PERIODIC | IE | EN (20 ms), NVIC ISER0 bit 0. `TIMER0_IRQHandler` writes INTCLR, toggles GPIO0.OUT bit 0 (LED D1) and counts `ticks`.
- **Proof:** `tests/test_2_timer.py`: console `tick=1 D1=1` .. `tick=6 D1=0`, six D1 edges on the board port in the order 1,0,1,0,1,0, five periods in about 0.100 s. Cosim compares the interrupt line and reports the period on both sides.
- **Gotchas:** in the emulator the first expiry comes one count early (LOAD instead of LOAD+1) and LOAD=0 never fires. VALUE is not compared in cosim. The clock gate blocks bus access only; the counter keeps running.
