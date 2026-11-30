# RS3100: an example chip given as RTL

RS3100 is a small Cortex-M3 microcontroller described only by its RTL and a
board guide, the way a fabless firmware team often receives a new chip
before any datasheet exists. It is the input for the RTL-to-emulator path of
EAC (`/eac:spec-from-rtl`) and for `eac cosim`, which checks the emulator
against this RTL.

| Path | What |
|---|---|
| `rtl/rs3100_top.v` | chip top: memory map, interrupts, resets, pads |
| `rtl/rs3100_periph.v` | peripheral subsystem: address decode, clock gating, Wishbone bus |
| `rtl/rs3100_sysctrl.v` | system control: chip id, reset cause, clock enables |
| `rtl/rs3100_timer.v` | 32-bit down counter with prescaler |
| `rtl/rs3100_ahb2wb.v` | AHB-Lite to Wishbone bridge |
| `rtl/arm/cm3_core.v` | Cortex-M3 placeholder (the Arm core is licensed, not included) |
| `rtl/ip/` | third-party IP, fetched by `fetch_ip.py` (not committed) |
| `rtl/files.f` | file list for simulators |
| `board/EVK.md` | the evaluation board: crystal, console, EEPROM, SPI flash, LEDs |

The integrated IP is OpenCores code fetched at pinned commits:

- UART0: uart16550, LGPL.
- I2C0: i2c_master, BSD-style.
- SPI0: simple_spi, BSD-style.
- GPIO0: gpio, LGPL.

```
python3 fetch_ip.py      # once; needs git and network access to github.com
```
