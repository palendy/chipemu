# SYSCTRL (0x4000_0000, no IRQ, `rtl/rs3100_sysctrl.v`)

- **What:** CHIPID (RO, 0x31000A01), RSTSTAT (w1c: POR, WDT, SW; 0x1 after power-on), SWRST (WO, key 0x5A5A0001), CLKEN (RW, reset 0x10), CLKRDY (RO), SCRATCH (RW).
- **Bit order of CLKEN/CLKRDY:** UART0 0, I2C0 1, SPI0 2, GPIO0 3, TIMER0 4 (`rs3100_sysctrl.v:32`, `rs3100_periph.v:60-62`). It is not the address-map order.
- **Model:** `generic` + `mirrors: CLKRDY[4:0] <- CLKEN[4:0]`, `ip/rs3100_sysctrl.yaml`. Every other block has `clock_gate: SYSCTRL.CLKRDY.<block>` in `chip.yaml`: with the bit at 0 the emulator returns 0, drops writes and warns `accessed while its clock is off`.
- **Firmware use:** `clk_enable()` in `main.c` writes CLKEN and polls CLKRDY; the banner prints CHIPID.
- **Proof:** `tests/test_1_console.py` (banner value and the CHIPID read in the trace), `tests/test_6_rules.py` (CLKRDY read as ready before any gated block is touched; no clock-off warning).
- **Gotchas:** CLKRDY is immediate here and 16 clocks late in the RTL (`rs3100_sysctrl.v:13,80-87`): firmware that skips the poll passes here and loses its first writes on silicon; cosim shows it. SWRST does not reset the emulated chip. Keep CLKEN bit 4 set or TIMER0 becomes unreachable.
