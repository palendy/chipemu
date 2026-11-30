# chip.yaml format

```yaml
chip:
  name: my_chip            # identifier; used for header and machine names
  title: Human name
  docs: [design-doc.pdf]   # where the facts came from

cpu:
  core: cortex-m4          # cortex-m0/m3/m4/m7/m33/m55, cortex-a7/a9/a15/a35/a53/a55/a57/a72/a76
  clock_hz: 48_000_000
  reset_vector: 0x0        # M: where the vector table is; A: RVBAR (AArch64) or 0 / 0xFFFF0000 (AArch32)
  nvic_irqs: 32            # Cortex-M only
  bitband: false           # Cortex-M3/M4: 0x22000000/0x42000000 bit-band aliases (STM32 has them)
  count: 1                 # Cortex-A: cores
  el3: true                # Cortex-A: EL3 implemented (boot at EL3)
  el2: false
  timer_hz: 25_000_000     # Cortex-A: generic timer (CNTFRQ)
  gic: {version: 2, dist_base: 0x08000000, cpu_base: 0x08010000, num_spi: 64}

memory:                    # kind: flash (download target, read-only to CPU) | rom | ram | alias
  - {name: FLASH, kind: flash, base: 0x0, size: 256K}
  - {name: SRAM,  kind: ram,   base: 0x20000000, size: 64K}
  - {name: BOOT,  kind: alias, of: FLASH, base: 0x0}   # second address of an earlier region

svd: vendor/chip.svd       # optional: take every peripheral (registers, fields, resets)
                           # from a CMSIS-SVD file; entries under peripherals: with the
                           # same name are layered on top (model, roles, irq, overrides)

peripherals:
  - name: UART0
    ip: ip/my_uart.yaml    # reusable IP block (registers + model + roles)
    base: 0x40001000
    size: 0x1000
    irq: 0                 # M: NVIC IRQn; A: GIC INTID (>= 32)
    clock_hz: 48_000_000   # timers: input clock
    overrides: {CHIPID: {reset: 0x12340001}}   # per-instance register changes
    # overrides can also patch single fields: {SR: {fields: {TC: {access: w0c}}}}
    mirrors: {CR.HSERDY: CR.HSEON}              # status field follows a control field on read
    irq_sources: [[SR.TXE, CR1.TXEIE]]          # extra IRQ: flag AND enable (any model)
    assumed: "why something here is a guess"

  - name: I2C1               # behaviour roles cannot express: a Python model on the PC
    model: host
    host_model: stm32_i2c_v1 # chipemu/host/models/*, or "module:Class" from the project dir
    irq: [31, 32]            # host models may drive several lines (bit i = irq[i])
```

A whole SVD-based chip is in `examples/chips/stm32f407/chip.yaml`.

Numbers accept `0x..`, decimals, `_` separators and `K`/`M`/`G` suffixes.

## IP block file

```yaml
ip_name: MY_UART
model: uart                # behaviour template, see table below
size: 0x100
registers:
  - name: DATA
    offset: 0x00
    access: rw             # rw | ro | wo | w1c | w0c | trigger (register-wide, when no fields)
    reset: 0x0
    fields:
      - {name: DATA, bits: "7:0", access: rw, reset: 0, doc: "..."}
  - name: STAT
    offset: 0x04
    fields:
      - {name: TXE, bits: 0, access: ro}
      - {name: DONE, bits: 2, access: w1c}      # write 1 to clear
      - {name: UIF, bits: 0, access: w0c}       # write 0 to clear (rc_w0), writing 1 keeps it
  - name: CMD
    offset: 0x08
    fields:
      - {name: START, bits: 0, access: trigger} # write 1 = action, reads back 0
roles:                     # which register/field plays which part of the behaviour
  tx_data: DATA.DATA       # forms: REG | REG.FIELD | REG[7:0] | !REG.FIELD (one bit, inverted)
assumptions:
  - "applies to every chip that uses this IP"
```

## Inverted roles

A one-bit flag or enable role can be bound to a bit of the opposite meaning with `!`:
`periodic: "!CTRL.ONESHOT"` (the timer is periodic while ONESHOT is 0), `tx_ready: "!STAT.TXBUSY"`.
The emulator reads the role as 1 when the bit is 0 and writes the complement. Allowed for
tx_ready, rx_valid, rx_irq_en, tx_irq_en, enable, irq_en, periodic, read_dir, nack, done, busy,
error, data_ready, xfer_done, cmd_done; `chipemu validate` rejects other roles and wider fields.

A one-shot timer (`periodic` reads 0) stops after its period and stays stopped, even while
`enable` is 1, until `enable` goes 0 then 1 or LOAD is written.

## Behaviour models and roles

| model | required roles | optional roles | behaviour |
|---|---|---|---|
| generic | - | - | registers keep values; RO/WO/W1C/trigger honoured |
| uart | tx_data | rx_data, tx_ready, rx_valid, rx_irq_en, tx_irq_en | write tx_data -> console; console input -> rx FIFO (16) |
| timer | load, irq_flag | enable, count, irq_en, periodic, prescale | LOAD+1 ticks per period at clock_hz/(prescale+1); sets irq_flag; IRQ = flag & irq_en; `count_up: true` makes `count` read 0..LOAD |
| gpio | out | in, set, clr, dir | out changes go to host `GPIOPort`; `in` reads host inputs |
| i2c | addr, tx_data, rx_data, start, stop, write, read | read_dir, nack, done, busy, irq_en | each trigger = one bus op to host `I2CDevice`; NACK when no device |
| spi | tx_data, rx_data | cs, rx_valid, done, busy, irq_en | write tx_data = 1-byte full-duplex transfer with host `SPIDevice` |
| mmc | arg, cmd_index, resp0, data | cmd_trigger, resp1-3, cmd_done, xfer_done, data_ready, error, irq_en | command to host `EMMC`; data via 32-bit FIFO register |
| pl011 | - | - | Arm PL011 UART (existing emulator model; no register list needed) |
| host | - | - | every access goes to a Python model on the PC (`host_model`); for vendor IP with state machines roles cannot express (STM32 I2C v1, EXTI). Registers still come from the spec. Slower (one socket round trip per access) |

`tx_ready` bits always read 1 and `busy` bits always read 0 (transfers are instant).
Interrupt lines are level: IRQ follows the status/enable roles.

When one write both sets and clears a GPIO pin (`set` and `clr` in one register,
like STM32 BSRR), set wins.

If a block does not fit a model, use `generic` and note it; the firmware can
still probe IDs, configure clocks, etc. If the firmware depends on behaviour no
model has, write a `host` model first (Python, no emulator rebuild); move it into
the runtimes (`runtime/qemu/chipemu-periph.c`, `runtime/renode/ChipEmuPeriph.cs`,
`chipemu/roles.py`) only when many chips need it.

## Emulators

The same `chip.emu.json`, board devices and tests run on QEMU (default) and on
Renode (`chipemu test --backend renode`, runtime `runtime/renode/ChipEmuPeriph.cs`
compiled by Renode at load time).
