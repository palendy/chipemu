---
name: spec-from-rtl
description: "Extract register maps, reset values, access types and interrupt wiring from Verilog/SystemVerilog RTL into EAC IP and chip YAML, citing file:line. Use for /spec-from-rtl or when emu-mode routes RTL input here."
disable-model-invocation: true
---

# Spec from RTL

Open a todo list: Scan, Read, Wire, Check.

## Scan

`eac rtl-scan <files>` lists candidate offsets from `localparam`/`` `define `` names and read-mux `case` items. It is a checklist, not the answer. Also look for generated register files (`*_reg_top.sv`, `*_csr.sv`, `regs.sv`, SystemRDL or IP-XACT next to them — use those first if present).

## Read

For each register block, follow `../emu-mode/references/rtl-reading.md`: write decode → writable bits; read mux → readable bits; W1C and self-clearing pulses; reset branch values; `irq = status & enable`. Cite `file:line` on every field.

## Wire

From the SoC top: interconnect address decode gives each instance's `base` and `size`; the interrupt concatenation into the NVIC/GIC gives `irq` (check the bit-0 convention); clock generator gives `clock_hz` when a fixed divider is visible, else `assumed:`.

Also from the top, because firmware sees them:
- Core configuration parameters (Cortex-M `NUM_IRQ`, priority bits, MPU present): `nvic_irqs`, `nvic_prio_bits`, `mpu_regions: 0` when there is no MPU.
- What the decoder does with an address nobody claims: an ERROR response stays unmapped (faults); a default slave that returns 0 is a `kind: raz` memory window over that range.
- Reset structure: a register write that pulls the system reset (`system_reset`, with `system_reset_key` when a key is compared), the cause bit it sets (`reset_cause`), and registers clocked by the power-on reset only (`keep_on_reset`).

## Know the IP

Standard IP inside the RTL has a built-in model; use it instead of rebuilding it from roles:

- 16550-compatible UART (OpenCores uart16550, DesignWare APB UART, 8250): `model: ns16550`, `reg_shift` from the integration (byte stride 0, word stride 2), no register list.
- OpenCores i2c_master: start from `ip-library/opencores/i2c_master.yaml` (built-in `i2c` model checked against the RTL with `eac cosim`): split `TXR`/`RXR` and `CR`/`SR` at the same offsets, `address_in_tx`, `stop_clears_nack` (the freecores version with slave mode resets its byte controller on every START/STOP), `read_sets_nack` with `send_nack: CR.ACK`, `enable: CTR.EN`, `bus_busy: SR.BUSY`, `clears: {CR.IACK: SR.IF}`. Check the version you have against the file's citations.
- Interconnect clock gating (a block answers only while a clock-ready bit is set): `clock_gate: SYSCTRL.CLKRDY.<block>`.
- A status bit that follows a control bit after a delay (clock ready): `mirrors`; a write-any-value clear register: `clears`.

Then write the `rtl:` section (bus, clock, resets, IRQ lines, pins; **cosim** Wire step) so the model can be checked against this RTL.

## Check

`eac validate`, `eac gen`. Then **model-ip**. Once a firmware test passes, **cosim**: the RTL is the judge of the model. Where RTL and the design document both exist and differ, RTL describes the silicon being built; cite both and raise the conflict.
