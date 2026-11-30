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
  count: 1                 # Cortex-A: cores
  el3: true                # Cortex-A: EL3 implemented (boot at EL3)
  el2: false
  timer_hz: 25_000_000     # Cortex-A: generic timer (CNTFRQ)
  gic: {version: 2, dist_base: 0x08000000, cpu_base: 0x08010000, num_spi: 64}

memory:                    # kind: flash (download target, read-only to CPU) | rom | ram
  - {name: FLASH, kind: flash, base: 0x0, size: 256K}
  - {name: SRAM,  kind: ram,   base: 0x20000000, size: 64K}

peripherals:
  - name: UART0
    ip: ip/my_uart.yaml    # reusable IP block (registers + model + roles)
    base: 0x40001000
    size: 0x1000
    irq: 0                 # M: NVIC IRQn; A: GIC INTID (>= 32)
    clock_hz: 48_000_000   # timers: input clock
    overrides: {CHIPID: {reset: 0x12340001}}   # per-instance register changes
    assumed: "why something here is a guess"
```

Numbers accept `0x..`, decimals, `_` separators and `K`/`M`/`G` suffixes.

## IP block file

```yaml
ip_name: MY_UART
model: uart                # behaviour template, see table below
size: 0x100
registers:
  - name: DATA
    offset: 0x00
    access: rw             # rw | ro | wo | w1c | trigger (register-wide, when no fields)
    reset: 0x0
    fields:
      - {name: DATA, bits: "7:0", access: rw, reset: 0, doc: "..."}
  - name: STAT
    offset: 0x04
    fields:
      - {name: TXE, bits: 0, access: ro}
      - {name: DONE, bits: 2, access: w1c}      # write 1 to clear
  - name: CMD
    offset: 0x08
    fields:
      - {name: START, bits: 0, access: trigger} # write 1 = action, reads back 0
roles:                     # which register/field plays which part of the behaviour
  tx_data: DATA.DATA       # forms: REG | REG.FIELD | REG[7:0]
assumptions:
  - "applies to every chip that uses this IP"
```

## Behaviour models and roles

| model | required roles | optional roles | behaviour |
|---|---|---|---|
| generic | - | - | registers keep values; RO/WO/W1C/trigger honoured |
| uart | tx_data | rx_data, tx_ready, rx_valid, rx_irq_en, tx_irq_en | write tx_data -> console; console input -> rx FIFO (16) |
| timer | load, irq_flag | enable, count, irq_en, periodic | counts load->0 at clock_hz; sets irq_flag; IRQ = flag & irq_en |
| gpio | out | in, set, clr, dir | out changes go to host `GPIOPort`; `in` reads host inputs |
| i2c | addr, tx_data, rx_data, start, stop, write, read | read_dir, nack, done, busy, irq_en | each trigger = one bus op to host `I2CDevice`; NACK when no device |
| spi | tx_data, rx_data | cs, rx_valid, done, busy, irq_en | write tx_data = 1-byte full-duplex transfer with host `SPIDevice` |
| mmc | arg, cmd_index, resp0, data | cmd_trigger, resp1-3, cmd_done, xfer_done, data_ready, error, irq_en | command to host `EMMC`; data via 32-bit FIFO register |
| pl011 | - | - | Arm PL011 UART (existing emulator model; no register list needed) |

`tx_ready` bits always read 1 and `busy` bits always read 0 (transfers are instant).
Interrupt lines are level: IRQ follows the status/enable roles.

If a block does not fit a model, use `generic` and note it; the firmware can
still probe IDs, configure clocks, etc. New behaviour models are added in
`runtime/qemu/chipemu-periph.c` + `chipemu/roles.py`.
