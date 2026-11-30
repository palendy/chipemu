# NX2200 feature map

One file per peripheral the bring-up firmware uses. "DS" is `docs/NX2200-datasheet.md` rev 0.7.

| Peripheral | Model | IRQn | Board device | Proven by | File |
|---|---|---|---|---|---|
| SYSCON | generic | - | - | `test_1_console` (CHIPID on console) | [syscon.md](syscon.md) |
| UART0 | uart | 10 (assumed, DS §3 vs §5) | console | `test_1_console` | [uart0.md](uart0.md) |
| TICK | timer | 11 | - | `test_2_tick` | [tick.md](tick.md) |
| PORT0 | gpio | - | `GPIOPort` (LED1 pin 5, button pin 2) | `test_2_tick`, `test_4_trace` | [port0.md](port0.md) |
| TWI0 | i2c | 12 | `EvkTempSensor` at 0x48 | `test_3_twi` | [twi0.md](twi0.md) |

Not exercised by the firmware yet: UART0 RX and its interrupt, TWI0 interrupt (DONEIE), the user button, the temperature registers, TICK ONESHOT.
