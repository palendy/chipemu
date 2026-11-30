# RS3100-EVK board user guide (rev B)

The RS3100 evaluation board carries the RS3100 MCU, a crystal, a USB-UART
bridge, a serial EEPROM, a SPI NOR flash, four LEDs and one push button.

## Clock and reset

| Item | Part | Connection |
|---|---|---|
| Crystal | 50.000 MHz oscillator | RS3100 `XTAL50` |
| Reset button SW1 | | RS3100 `PORn`, active low, 10 k pull-up |

There is no PLL on RS3100: the 50 MHz crystal is the CPU, bus and peripheral
clock.

## Console

| Item | Part | Connection |
|---|---|---|
| USB-UART bridge U5 | FT230X | RS3100 `UART0_TX` -> bridge RXD, bridge TXD -> `UART0_RX` |

The reference firmware uses 115200 baud, 8 data bits, no parity, 1 stop bit.

## I2C0

`I2C0_SCL` and `I2C0_SDA` have 4.7 k pull-ups to 3.3 V.

| Device | Part | 7-bit address | Notes |
|---|---|---|---|
| U7 serial EEPROM | Microchip 24LC256 (32 KB) | 0x50 (A2..A0 = 000) | 2-byte memory address, 64-byte pages, write cycle up to 5 ms |

Nothing else is on I2C0; the footprint U8 (address 0x51) is not populated.

## SPI0

| Device | Part | Connection |
|---|---|---|
| U9 SPI NOR flash | Winbond W25Q128JV (16 MB) | `SPI0_SCK`, `SPI0_MOSI`, `SPI0_MISO`; chip select CS# on **GPIO0[8]**, active low, 10 k pull-up |

The flash is used in SPI mode 0. Its JEDEC ID (command 0x9F) is EF 40 18.

## GPIO0

| Line | Function | Polarity |
|---|---|---|
| GPIO0[0] | LED D1 (green) | high = on |
| GPIO0[1] | LED D2 (green) | high = on |
| GPIO0[2] | LED D3 (amber) | high = on |
| GPIO0[3] | LED D4 (red) | high = on |
| GPIO0[4] | Push button SW2 | pressed = low (10 k pull-up) |
| GPIO0[8] | SPI NOR CS# | low = selected |
| others | header J4 | not connected on the board |
