# DM4100 Microcontroller — Design Specification (excerpt)

*Fictional sample chip used to demonstrate chipemu. Rev 0.3, pre-silicon.*

## 1. Overview

DM4100 is a low-power MCU built around an Arm Cortex-M4 core (whether the FPU is
implemented is TBD in this revision) running at 48 MHz from the internal oscillator.
It is aimed at sensor-hub applications and integrates:

- 256 KiB embedded flash at 0x0000_0000 (execute in place; boot from here)
- 64 KiB SRAM at 0x2000_0000
- 1x UART, 1x 32-bit timer, 16-bit GPIO, I2C master, SPI master, eMMC host

## 2. Memory map

| Region   | Start       | End         | Notes                        |
|----------|-------------|-------------|------------------------------|
| FLASH    | 0x0000_0000 | 0x0003_FFFF | vector table at 0x0          |
| SRAM     | 0x2000_0000 | 0x2000_FFFF |                              |
| SYSCTRL  | 0x4000_0000 | 0x4000_0FFF | chip ID, clock enables       |
| UART0    | 0x4000_1000 | 0x4000_1FFF | DEMO_UART v1.2               |
| TIMER0   | 0x4000_2000 | 0x4000_2FFF | DEMO_TIMER v2.0              |
| GPIO0    | 0x4000_3000 | 0x4000_3FFF | DEMO_GPIO v1.0, LED on pin 3 |
| I2C0     | 0x4000_4000 | 0x4000_4FFF | DEMO_I2C v1.1                |
| SPI0     | 0x4000_5000 | 0x4000_5FFF | DEMO_SPI v1.0, boot NOR on CS0 |
| MMC0     | 0x4000_6000 | 0x4000_6FFF | DEMO_MMC v0.9                |

## 3. Interrupts (NVIC)

| IRQn | Source |
|------|--------|
| 0    | UART0  |
| 1    | TIMER0 |
| 3    | I2C0   |
| 4    | SPI0   |
| 5    | MMC0   |

32 external interrupt lines are implemented.

## 4. Clocks

All peripherals run from PCLK. PCLK is derived from HCLK by a divider whose
reset value is described in the clock section of a later revision.

## 5. SYSCTRL

CHIPID (offset 0x00, RO) reads `0x4D41_0001` on this chip. Other registers as
in the DEMO_SYSCTRL IP specification.
