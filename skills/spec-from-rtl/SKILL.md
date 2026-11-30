---
name: spec-from-rtl
description: "Extract register maps, reset values, access types and interrupt wiring from Verilog/SystemVerilog RTL into chipemu IP and chip YAML, citing file:line. Use for /spec-from-rtl or when emu-mode routes RTL input here."
disable-model-invocation: true
---

# Spec from RTL

Open a todo list: Scan, Read, Wire, Check.

## Scan

`chipemu rtl-scan <files>` lists candidate offsets from `localparam`/`` `define `` names and read-mux `case` items. It is a checklist, not the answer. Also look for generated register files (`*_reg_top.sv`, `*_csr.sv`, `regs.sv`, SystemRDL or IP-XACT next to them — use those first if present).

## Read

For each register block, follow `../emu-mode/references/rtl-reading.md`: write decode → writable bits; read mux → readable bits; W1C and self-clearing pulses; reset branch values; `irq = status & enable`. Cite `file:line` on every field.

## Wire

From the SoC top: interconnect address decode gives each instance's `base` and `size`; the interrupt concatenation into the NVIC/GIC gives `irq` (check the bit-0 convention); clock generator gives `clock_hz` when a fixed divider is visible, else `assumed:`.

## Check

`chipemu validate`, `chipemu gen`. Then **model-ip**. Where RTL and the design document both exist and differ, RTL describes the silicon being built; cite both and raise the conflict.
