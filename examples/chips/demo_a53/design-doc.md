# DA5300 Application Processor — Design Specification (excerpt)

*Fictional sample chip used to demonstrate chipemu. Rev 0.2, pre-silicon.*

## 1. Overview

Single Cortex-A53 (AArch64, EL3 implemented, EL2 not implemented) at 1 GHz,
GIC-400 (GICv2) interrupt controller, 25 MHz system counter. Reuses the same
peripheral IP as DM4100 except the console UART, which is an Arm PL011.

The core comes out of reset in AArch64 EL3 executing from the XIP NOR flash
at 0x0 (RVBAR = 0x0).

## 2. Memory map

| Region      | Start       | Size    | Notes                     |
|-------------|-------------|---------|---------------------------|
| NOR (XIP)   | 0x0000_0000 | 16 MiB  | boot image                |
| SRAM        | 0x0400_0000 | 256 KiB | on-chip                   |
| GICD        | 0x0800_0000 | 4 KiB   | GIC-400 distributor       |
| GICC        | 0x0801_0000 | 8 KiB   | GIC-400 CPU interface     |
| UART0       | 0x0900_0000 | 4 KiB   | PL011                     |
| SYSCTRL     | 0x0910_0000 | 4 KiB   | CHIPID = 0x44A5_0001      |
| TIMER0      | 0x0920_0000 | 4 KiB   | DEMO_TIMER, 100 MHz clock |
| GPIO0       | 0x0930_0000 | 4 KiB   | DEMO_GPIO                 |
| I2C0        | 0x0940_0000 | 4 KiB   | DEMO_I2C                  |
| SPI0        | 0x0950_0000 | 4 KiB   | DEMO_SPI                  |
| MMC0        | 0x0960_0000 | 4 KiB   | DEMO_MMC                  |
| DRAM        | 0x4000_0000 | 256 MiB | LPDDR4                    |

## 3. Interrupts (GIC SPI)

| SPI | INTID | Source |
|-----|-------|--------|
| 1   | 33    | UART0  |
| 2   | 34    | TIMER0 |
| 4   | 36    | I2C0   |
| 5   | 37    | SPI0   |
| 6   | 38    | MMC0   |

GIC-400 is configured with 64 SPIs. Architected timer PPIs follow SBSA
(non-secure EL1 physical timer = INTID 30).
