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
  nvic_prio_bits: 4        # Cortex-M: implemented priority bits (__NVIC_PRIO_BITS); NVIC_IPR keeps the top N.
                           #   Not given: SVD <nvicPrioBits>, else 8 (M0: 2) and an assumption in the report
  mpu_regions: 8           # Cortex-M: 0 = no MPU (MPU_TYPE reads 0), 8 or 16. Not given: the core's default
                           #   (SVD <mpuPresent>false also means 0)
  count: 1                 # Cortex-A: cores
  el3: true                # Cortex-A: EL3 implemented (boot at EL3)
  el2: false
  timer_hz: 25_000_000     # Cortex-A: generic timer (CNTFRQ)
  gic: {version: 2, dist_base: 0x08000000, cpu_base: 0x08010000, num_spi: 64}

memory:                    # kind: flash (download target, read-only to CPU) | rom | ram | alias | raz
  - {name: FLASH, kind: flash, base: 0x0, size: 256K}
  - {name: SRAM,  kind: ram,   base: 0x20000000, size: 64K}
  - {name: BOOT,  kind: alias, of: FLASH, base: 0x0}   # second address of an earlier region
  - {name: APB_WIN, kind: raz, base: 0x40000000, size: 64K}
    # raz: the bus answers but nothing is there: reads 0, writes ignored, no bus error
    # (an interconnect default slave). Memories and peripherals inside it take precedence.
    # Without it, an unmapped access faults (BusFault / data abort), like an AHB ERROR response.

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
    #        {MIS.INT: "RIS.INT & CTRL.IE"}       # ... or the AND of two fields
    #        {"CLKRDY[4:0]": "CLKEN[4:0]"}         # ... whole bit ranges too
    irq_sources: [[SR.TXE, CR1.TXEIE]]          # extra IRQ: flag AND enable (any model)
    clears: {INTCLR: RIS.INT, CR.IACK: SR.IF}   # any write to INTCLR / writing 1 to CR.IACK clears the field
    clock_gate: SYSCTRL.CLKRDY.UART0            # while that bit is 0: reads 0, writes dropped (warned once)
    system_reset: SWRST                         # a write here resets the whole chip (REG: any nonzero write,
    system_reset_key: 0x5A5A0001                #   REG.FIELD: writing 1); with a key, only that 32-bit value
    reset_cause: RSTSTAT.SW                     # set after a reset this peripheral requested
    keep_on_reset: [RSTSTAT, SCRATCH]           # only power-on reset clears these (survive SWRST, SYSRESETREQ)
    assumed: "why something here is a guess"

  - name: I2C1               # behaviour roles cannot express: a Python model on the PC
    model: host
    host_model: stm32_i2c_v1 # eac/host/models/*, or "module:Class": module from the firmware
                           # project dir, or next to chip.yaml / its models/ or ip/ folder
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

Two registers may share an offset when one is read-only and the other write-only
(OpenCores I2C: `TXR` wo / `RXR` ro at 0x0C, `CR` wo / `SR` ro at 0x10), or when
they sit in exclusive banks:

```yaml
  - {name: DLL, offset: 0x00, bank: LCR.DLAB}    # visible while LCR.DLAB = 1
  - {name: RBR, offset: 0x00, access: ro, bank: "!LCR.DLAB"}
```

## Built-in standard IP

| model | what | options |
|---|---|---|
| `ns16550` | 16550-compatible UART (8250/16550A, DesignWare APB UART, OpenCores uart16550): RBR/THR, IER, IIR/FCR, LCR, MCR, LSR, MSR, SCR; DLL/DLM behind LCR.DLAB; 16-byte FIFOs with the FCR trigger level; IIR priorities (line status, RX data 0x04, timeout 0x0C, THR empty 0x02); THRE interrupt cleared by an IIR read or a THR write | `reg_shift: 0` (byte stride) or `2` (word stride); registers are generated, list none |
| `pl011` | Arm PL011 | none |

## Model options

| model | option | meaning |
|---|---|---|
| timer | `oneshot_clears_enable: true` | a one-shot expiry clears `enable` (RTL that drops EN itself) |
| timer | `count_up: true` | `count` reads 0..LOAD |
| i2c | `address_in_tx: true` | START+WRITE sends `tx_data` as the address byte (OpenCores: TXR = addr<<1 \| R/W, CR = STA\|WR); `addr` not needed |
| i2c | `stop_clears_nack: true` | a STOP clears `nack` (OpenCores i2c with slave mode resets its byte controller on any START/STOP, so SR.RXACK reads 0 after STO: read it before the stop) |
| i2c | `read_sets_nack: true` | after a read, `nack` shows the bit the master sent (`send_nack`, OpenCores CR.ACK); needs `send_nack` and `nack` |
| i2c | `enable` role bound | commands are ignored while it is 0 (OpenCores CTR.EN) |

## RTL section (for `eac cosim`)

When the chip's RTL exists, describe how to drive it. `eac test --record` records each
test and `eac cosim` replays it into this RTL (cocotb with Icarus or Verilator):

```yaml
rtl:
  files: rtl/files.f                 # file list (+incdir+, +define+, -f) or a list of files
  top: rs3100_periph                 # the module whose bus port the CPU drives
  defines: {SIM: 1}
  clock: {port: clk, hz: 50_000_000}
  resets: {por_n: 0, rst_n: 0}       # port: active level
  tie: {test_mode: 0}                # inputs held constant
  bus:
    protocol: wishbone               # wishbone (classic) | apb
    base: 0x40000000                 # CPU address of bus offset 0
    ports: {adr: wb_adr}             # defaults: wb_adr wb_dat_w wb_dat_r wb_sel wb_we wb_cyc wb_stb wb_ack
                                     #           (apb: paddr psel penable pwrite pwdata prdata pready pstrb)
  irqs: {TIMER0: "irq[0]", UART0: "irq[1]"}
  pins:                              # bit-level models play the board devices the test used
    UART0: {uart: {tx: uart0_tx, rx: uart0_rx}}           # baud from DLL/DLM or `baud:`
    I2C0: {i2c: {scl_o: i2c0_scl_o, scl_oen: i2c0_scl_oen, scl_i: i2c0_scl_i,
                 sda_o: i2c0_sda_o, sda_oen: i2c0_sda_oen, sda_i: i2c0_sda_i}}   # or scl_oe/sda_oe
    SPI0: {spi: {sck: spi0_sck, mosi: spi0_mosi, miso: spi0_miso, mode: 0}}
    GPIO0: {gpio: {o: gpio0_o, oe: gpio0_oe, i: gpio0_i}}
  ignore: ["TIMER0.VALUE"]           # reads not compared ("P.REG" or "P.REG:mask")
  no_retry: ["DMA0.POP"]             # reads with side effects: compared once, never re-read
  wait_budget_cycles: 500000         # how long a read may take to show the emulator's value
```

## Inverted roles

A one-bit flag or enable role can be bound to a bit of the opposite meaning with `!`:
`periodic: "!CTRL.ONESHOT"` (the timer is periodic while ONESHOT is 0), `tx_ready: "!STAT.TXBUSY"`.
The emulator reads the role as 1 when the bit is 0 and writes the complement. Allowed for
tx_ready, rx_valid, rx_irq_en, tx_irq_en, enable, irq_en, periodic, read_dir, nack, done, busy,
bus_busy, send_nack, error, data_ready, xfer_done, cmd_done; `eac validate` rejects other roles and wider fields.

A one-shot timer (`periodic` reads 0) stops after its period and stays stopped, even while
`enable` is 1, until `enable` goes 0 then 1 or LOAD is written.

## Behaviour models and roles

| model | required roles | optional roles | behaviour |
|---|---|---|---|
| generic | - | - | registers keep values; RO/WO/W1C/trigger honoured |
| uart | tx_data | rx_data, tx_ready, rx_valid, rx_irq_en, tx_irq_en | write tx_data -> console; console input -> rx FIFO (16) |
| timer | load, irq_flag | enable, count, irq_en, periodic, prescale | LOAD+1 ticks per period at clock_hz/(prescale+1); sets irq_flag; IRQ = flag & irq_en; `count_up: true` makes `count` read 0..LOAD |
| gpio | out | in, set, clr, dir | out changes go to host `GPIOPort`; `in` reads host inputs |
| i2c | addr, tx_data, rx_data, start, stop, write, read | read_dir, nack, done, busy, bus_busy, send_nack, enable, irq_en | each trigger = one bus op to host `I2CDevice`; NACK when no device; `bus_busy` is 1 from START to STOP |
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
the runtimes (`runtime/qemu/eac-periph.c`, `runtime/renode/EacPeriph.cs`,
`eac/roles.py`) only when many chips need it.

## Emulators

The same `chip.emu.json`, board devices and tests run on QEMU (default) and on
Renode (`eac test --backend renode`, runtime `runtime/renode/EacPeriph.cs`
compiled by Renode at load time).

Renode 1.15 has no cortex-a7, a35, a57 or a72 CPU type. EAC runs them there as the nearest
core of the same architecture (a7 as a15; a35, a57, a72 as a53) and says so in the
generated `.repl`. MIDR and implementation-defined registers then differ from QEMU.
