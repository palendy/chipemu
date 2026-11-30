# TICK (0x5000_2000, IRQn 11, DS §6)

- **What:** 32-bit down counter at PCLK. LOAD, VALUE, CTRL (RUN, IE, ONESHOT), FLAG (TF, write 1 to clear).
- **Model:** `timer`, `ip/nx_tick.yaml`, `clock_hz: 32_000_000` (64 MHz / (PCLKDIV reset 1 + 1)). Roles: load, count=VALUE, enable=CTRL.RUN, irq_en=CTRL.IE, irq_flag=FLAG.TF. IRQ line = TF and IE.
- **Firmware use:** LOAD = PCLK/10, CTRL = RUN|IE, handler `TICK_IRQHandler` in `main.c` clears TF, counts, toggles LED1.
- **Drive:** nothing from the host; observe through the console (`tick=N LED1=x`) and PORT0.
- **Proof:** `tests/test_2_tick.py`: six `tick=` lines (the counter is only incremented in the handler), six LED1 toggles, 5 periods in about 0.5 s.
- **Gotchas:** ONESHOT=1 is not modelled (always reloads). Period is LOAD then LOAD+1 counts; the datasheet does not say which. PCLKDIV changes are ignored. Emulated time follows host time, so timing checks use loose bounds.
