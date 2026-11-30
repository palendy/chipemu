# NX2200 "Nexa" IoT microcontroller — Preliminary datasheet, rev 0.7

## 1. Overview

The NX2200 is a low-power IoT MCU built around an Arm Cortex-M33 core
(no TrustZone partitioning is used by default firmware; the core resets in Secure state).
The core runs from HCLK = 64 MHz after reset (internal oscillator, factory trimmed).

## 2. Memory map

| Region   | Base        | Size   | Notes                                   |
|----------|-------------|--------|-----------------------------------------|
| FLASH    | 0x0000_0000 | 512 KB | Boot: vector table at 0x0               |
| SRAM     | 0x2000_0000 | 128 KB |                                          |
| SYSCON   | 0x5000_0000 | 4 KB   | System control                          |
| UART0    | 0x5000_1000 | 4 KB   |                                          |
| TICK     | 0x5000_2000 | 4 KB   | 32-bit down-counting tick timer         |
| PORT0    | 0x5000_3000 | 4 KB   | 16 GPIO pins                            |
| TWI0     | 0x5000_4000 | 4 KB   | Two-wire (I2C) master                   |

## 3. Interrupts (NVIC)

| IRQn | Source |
|------|--------|
| 10   | UART0  |
| 11   | TICK   |
| 12   | TWI0   |

The NVIC implements 32 external interrupt lines.

## 4. SYSCON

| Offset | Name    | Access | Reset       | Description |
|--------|---------|--------|-------------|-------------|
| 0x00   | CHIPID  | RO     | 0x2200_0001 | Part number and revision |
| 0x04   | PCLKDIV | RW     | 0x0000_0001 | APB clock divider: PCLK = HCLK / (PCLKDIV + 1) |
| 0x08   | RSTCAUSE| RO     | 0x0000_0001 | bit0 POR |

## 5. UART0

8N1 UART. UART0 raises interrupt line 9 when a received byte is available and
RXIE is set.

| Offset | Name | Access | Reset | Fields |
|--------|------|--------|-------|--------|
| 0x00 | CTRL | RW | 0x0 | bit0 EN, bit1 RXIE |
| 0x04 | STAT | RO | 0x0 | bit0 TXBUSY: 1 while a byte is being sent; write TXD only when 0. bit1 RXAVAIL: a byte is waiting in RXD |
| 0x08 | TXD  | WO | 0x0 | [7:0] byte to send |
| 0x0C | RXD  | RO | 0x0 | [7:0] received byte; reading clears RXAVAIL |
| 0x10 | BAUD | RW | 0x0 | [15:0] divider = PCLK / baud |

## 6. TICK timer

TICK counts down from LOAD at the PCLK rate. When it reaches zero it sets
FLAG.TF and, unless ONESHOT is set, reloads LOAD and continues.

| Offset | Name  | Access | Reset | Fields |
|--------|-------|--------|-------|--------|
| 0x00 | LOAD  | RW | 0x0 | [31:0] reload value |
| 0x04 | VALUE | RO | 0x0 | [31:0] current count |
| 0x08 | CTRL  | RW | 0x0 | bit0 RUN, bit1 IE (interrupt enable), bit2 ONESHOT |
| 0x0C | FLAG  | RW | 0x0 | bit0 TF, write 1 to clear |

## 7. PORT0 (GPIO)

| Offset | Name | Access | Reset | Fields |
|--------|------|--------|-------|--------|
| 0x00 | DOUT | RW | 0x0 | [15:0] output levels |
| 0x04 | DIN  | RO | 0x0 | [15:0] pin levels |
| 0x08 | DIR  | RW | 0x0 | [15:0] 1 = output |
| 0x0C | DSET | WO | 0x0 | [15:0] write 1 to set DOUT bits |
| 0x10 | DCLR | WO | 0x0 | [15:0] write 1 to clear DOUT bits |

## 8. TWI0 (I2C master)

Byte-level master. Software writes the target address to ADDR, then issues
commands in CMD. Each command completes before the next bus cycle; DONE is set
when a command finishes.

| Offset | Name | Access | Reset | Fields |
|--------|------|--------|-------|--------|
| 0x00 | ADDR | RW | 0x0 | [6:0] 7-bit target address, bit7 RD (1 = read transfer) |
| 0x04 | DATA | RW | 0x0 | [7:0] byte to send (WR) or byte received (RD) |
| 0x08 | CMD  | WO | 0x0 | bit0 START (address phase), bit1 STOP, bit2 WR (send DATA), bit3 RD (receive one byte into DATA) |
| 0x0C | STAT | RW | 0x0 | bit0 DONE (write 1 to clear), bit1 NACK (RO, last byte not acknowledged), bit2 BUSY (RO) |
| 0x10 | IE   | RW | 0x0 | bit0 DONEIE |

## 9. Evaluation board (NX2200-EVK)

- LED1 on PORT0 pin 5 (active high).
- User button on PORT0 pin 2 (high when pressed).
- UART0 is the debug console.
- Temperature sensor on TWI0 at 7-bit address 0x48: register 0x0F WHO_AM_I
  reads 0xA1; register 0x00/0x01 temperature (MSB first, 1/256 degC).
