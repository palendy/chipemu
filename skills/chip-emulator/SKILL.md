---
name: chip-emulator
description: Build a PC emulator of an Arm Cortex-M or Cortex-A chip from its design documents, IP-XACT or RTL, and build/download/run/test/debug firmware on it before silicon. Use when the user shares a datasheet, register map, memory map, IP spec, IP-XACT XML or RTL and wants to run or test firmware without hardware.
---

# Chip emulator (chipemu)

chipemu turns a chip description (`chip.yaml`) into a running emulator. QEMU is
built once with the generic `chipemu` machine; every chip is just a spec file.
Your job is the part that needs judgment: reading the design inputs and writing
an accurate `chip.yaml`, then driving the firmware workflow.

The Python tool is in this plugin's root (two directories above this file).
If `chipemu` is not on PATH: `pip install -e <plugin-root>`.
If QEMU is not set up: `chipemu setup-qemu --qemu-src <qemu-8.2.x-source>`
(one-off, ~10 min; `apt-get source qemu` on Ubuntu 24.04 gives 8.2.2).

## 1. Write chip.yaml from the design inputs

Read `reference/spec-format.md` first. Then, by input type:

- **Design doc / datasheet (PDF, Word, Markdown, Confluence)**: take core, clocks,
  memory map, interrupt table, and each peripheral's register table.
- **IP-XACT**: `chipemu import-ipxact comp.xml -o ip/<ip>.yaml` gives registers,
  fields, access and resets exactly. You still choose `model` and `roles`.
- **RTL**: `chipemu rtl-scan rtl/*.sv` lists candidate offsets; then read the
  register block RTL (address decode, write enables, W1C logic, reset values).
  See `reference/from-rtl.md`.
- **SystemRDL / UVM RAL / C headers**: read them directly; they are register
  maps already.

Rules:
- One IP file per reusable IP block (`ip/<name>.yaml`); chips reference it with
  `ip:` and set only base, irq, clock and `overrides`.
- Pick the behaviour `model` (uart, timer, gpio, i2c, spi, mmc, generic, pl011)
  and bind `roles` to the IP's own registers/fields. If nothing fits, use
  `generic` and say so: the registers still read/write with correct reset values.
- Anything not stated in the inputs gets `assumed: "<what and why>"`. Never
  silently guess a clock, IRQ number, reset value or access type.
- IRQ numbers: Cortex-M = NVIC IRQn (0-based external). Cortex-A = GIC INTID
  (SPI n = 32+n). Datasheets mix these; check which one the table uses.

Then run `chipemu validate chip.yaml` and fix every ERROR.
`chipemu gen chip.yaml` writes `build/model-report.md`: show the user the
assumptions list and ask them to confirm or correct those items.

## 2. Firmware workflow

A firmware project has a `chipemu.yaml` (chip, toolchain, build command,
firmware path, devices file, tests). Copy `examples/firmware/demo_m4` or
`demo_a53` as a template.

| Step | Command | Notes |
|---|---|---|
| Build | `chipemu build [--toolchain gcc\|armclang\|armcc]` | regenerates `<chip>_regs.h`, runs make with TOOLCHAIN/CHIP_INC |
| Download | `chipemu flash [fw.elf\|.hex\|.bin]` | writes the boot flash image like a flash programmer |
| Run | `chipemu run` | UART on the terminal; `--trace` logs every register access |
| Debug | `chipemu debug` | halts at reset, GDB server on :1234 |
| Test | `chipemu test` | runs `tests/test_*.py` against the emulator |

`--load elf` runs the ELF directly instead of booting from the flash image.

## 3. Board devices on the PC (I2C, SPI, eMMC, GPIO)

`devices.py` in the firmware project returns the virtual board:
`{"I2C0": [I2CEeprom(0x50)], "SPI0": SPINorFlash(), "MMC0": EMMC("emmc.img"), "GPIO0": GPIOPort()}`.
Every bus transaction the firmware makes is answered by these Python objects
(see `chipemu/host/devices.py`). To model a new part (sensor, PMIC, codec),
subclass `I2CDevice` / `SPIDevice`; to inject faults, return NACK / error.

Tests use `chipemu.host.Emulator`:
```python
with Emulator(project.chip, firmware=fw, devices=devs) as emu:
    emu.uart.expect("boot ok"); emu.uart.write("cmd\r"); assert devs["GPIO0"].toggles(3) > 2
```

## 4. Reporting back

Tell the user what is modelled, what is `generic` only, and the assumptions
list. Unmodelled register accesses show up with `chipemu run --trace` as
`(unmodelled)`; use them to find what the firmware touches that the spec lacks.
