# GPIO0 (0x4000_5000, IRQ4, OpenCores gpio with 31 lines, board `EVK.md` GPIO0)

- **What:** IN 0x00 (RO), OUT 0x04, OE 0x08 (1 = pad driven), INTE 0x0C, PTRIG 0x10, AUX 0x14, CTRL 0x18 (INTE 0, INTS 1), INTS 0x1C, ECLK 0x20, NEC 0x24. Bits [30:0].
- **Model:** `gpio`, `ip/oc_gpio.yaml`: `out: OUT.OUT`, `in: IN`, `dir: OE.OE`.
- **Board device:** `EvkGpio` in `devices.py`: D1..D4 on pins 0..3 (high = on), SW2 on pin 4 (pressed = low, `port.press(4, active_high=False)`), flash CS# on pin 8. `port.history` holds (time, OUT) pairs, `port.toggles(pin)` counts edges, `port.wait_for(pred)` waits.
- **Firmware use:** `gpio_init()`: OUT=0x100 (CS# high) then OE=0x10F. `TIMER0_IRQHandler` toggles bit 0; `flash_select()` drives bit 8.
- **Proof:** `tests/test_2_timer.py` (D1 edges), `tests/test_5_flash.py` (CS# framing), `tests/test_6_rules.py` (OE written with bits 0 and 8, OUT[8] high first).
- **Gotchas:**
  - The board sees OUT whatever OE says; on the RTL the pad needs OE. Cosim compares only driven pins.
  - IN returns board inputs only; on the RTL it also reads back driven outputs.
  - Interrupts, AUX and ECLK are plain registers here.
  - RTL bus hazard: a GPIO0 access at an address with bits [1:0] != 0, or at offsets 0x40-0xFF, gets no ack and hangs the CPU (`gpio_top.v:344-346,373-374`). The emulator does not hang. Use the generated `GPIO0_*` macros (32-bit, aligned).
