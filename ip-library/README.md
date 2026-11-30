# IP library

Register maps and behaviour bindings for third-party IP, each written from the IP's RTL
with `file:line` citations and checked against that RTL with `eac cosim`. Reference one
from a chip with `ip: <path>` and set only `base`, `irq`, `clock_hz` and the integration
(for 8-bit IP on a 32-bit bus, `reg_shift` or the register stride).

| File | IP | Source checked | Model |
|---|---|---|---|
| `opencores/uart16550.yaml` | OpenCores uart16550 (olofk/uart16550 dbc4d72) | RS3100 cosim | built-in `ns16550` |
| `opencores/i2c_master.yaml` | OpenCores i2c master with slave mode (freecores/i2c 3b067f0) | RS3100 cosim | built-in `i2c` + options |
| `opencores/simple_spi.yaml` | OpenCores simple_spi (freecores/simple_spi 61c39a5) | RS3100 cosim | built-in `spi` |
| `opencores/gpio.yaml` | OpenCores gpio (freecores/gpio 73eafb0) | RS3100 cosim | built-in `gpio` |

The files were written by the RS3100 acceptance run (`examples/acceptance/rs3100`), so
their stride and size notes cite the RS3100 integration (`rtl/rs3100_periph.v`). Another
integration checks those lines against its own interconnect.

A different version of the same IP can differ in exactly the behaviours these files pin
down (RXACK after STOP, for one). Compare the cited lines with your RTL before reuse, and
run `eac cosim`.
