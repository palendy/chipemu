# PORT0 (0x5000_3000, DS §7, board DS §9)

- **What:** 16 GPIO pins. DOUT, DIN, DIR (1 = output), DSET, DCLR.
- **Model:** `gpio`, `ip/nx_port.yaml`. Roles: out, in, dir, set, clr.
- **Board device:** `GPIOPort` under `"PORT0"` in `devices.py`. LED1 = pin 5 (active high), user button = pin 2 (high when pressed).
- **Drive:** `port.set_input(2, 1)` or `port.press(2)` for the button; `port.out`, `port.history`, `port.toggles(5)`, `port.wait_for(pred, timeout)` for outputs.
- **Proof:** `tests/test_2_tick.py` (LED1 sequence 1,0,1,0,1,0 and no other pin changes); `tests/test_4_trace.py` (DIR written with bit 5).
- **Gotchas:** the board sees DOUT even when DIR=0, so an LED test alone does not prove DIR was set. DIN returns host inputs only, not DOUT readback. The firmware does not read the button yet.
