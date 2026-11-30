# RS3100 feature map

One file per block the bring-up firmware uses. Sources are RTL `file:line` (paths under `rtl/`) and `board/EVK.md`.

| Feature | Block | Board device | Test |
|---|---|---|---|
| [sysctrl.md](sysctrl.md) | SYSCTRL 0x4000_0000: CHIPID, clock enables | none | `test_1_console`, `test_6_rules` |
| [uart0.md](uart0.md) | UART0 0x4000_2000, IRQ1: console | host console socket (USB-UART bridge U5) | `test_1_console` |
| [timer0.md](timer0.md) | TIMER0 0x4000_1000, IRQ0 | LED D1 through GPIO0[0] | `test_2_timer` |
| [i2c0.md](i2c0.md) | I2C0 0x4000_3000, IRQ2 | `Eeprom24LC256` at 0x50; nothing at 0x51 | `test_3_eeprom`, `test_4_nack` |
| [spi0.md](spi0.md) | SPI0 0x4000_4000, IRQ3 | `W25Q128JV`, CS# on GPIO0[8] | `test_5_flash` |
| [gpio0.md](gpio0.md) | GPIO0 0x4000_5000, IRQ4 | `EvkGpio`: LEDs D1..D4, SW2, flash CS# | `test_2_timer`, `test_5_flash`, `test_6_rules` |

Rules that hold for every block:

- A block answers only while its `SYSCTRL.CLKRDY` bit is 1 (`rs3100_periph.v:60-70`). After reset only TIMER0 is on.
- Use 32-bit accesses. 8-bit IP registers (UART0, I2C0, SPI0) are at a 4-byte stride with data on bits [7:0] (`rs3100_periph.v:11-13`).
- The emulator is instant. Every wait in the firmware (THRE, TIP, RFEMPTY, CLKRDY) is real on the RTL; `eac cosim` lists them under "Where the RTL took time".
