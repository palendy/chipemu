---
name: spec-from-docs
description: "Extract an EAC chip or IP description from design documents, datasheets, IP specs or vendor headers (PDF, Word, Markdown, Confluence export, C header), with a source on every value. Use for /spec-from-docs or when the emu-mode New chip / Add an IP block playbook routes here."
disable-model-invocation: true
---

# Spec from docs

Open a todo list with one entry per phase before reading anything: Locate, Chip level, Blocks, Check.

## Phase A: Locate

1. List each input with its revision and date. Text-extract PDFs first (`pdftotext -layout`) so tables keep their columns; keep page numbers.
2. Find the sections that carry facts: core and features, memory map, interrupt table, clock tree, one register-map section per block, revision history.
3. Note conventions before reading values: register width, offset vs absolute addresses, bit numbering, "reserved" handling, IRQ numbering (NVIC IRQn, GIC SPI number, or INTID), reset value notation.

## Phase B: Chip level

Write `chip`, `cpu`, `memory` and the peripheral instance list in `chip.yaml` (format: `../emu-mode/references/spec-format.md`). Convert IRQ numbers to the EAC convention (Cortex-M: IRQn from 0; Cortex-A: GIC INTID, SPI n = 32 + n) and cite the table. A peripheral without an interrupt line has no `irq`.

Cortex-M core options from the "core configuration" table (`__NVIC_PRIO_BITS`, MPU present): `nvic_prio_bits`, `mpu_regions`. Reserved address ranges documented as "reads 0, writes ignored" are `kind: raz` windows; ranges documented as "bus error" stay unmapped. A software-reset register goes on its block as `system_reset` (+ `system_reset_key`, `reset_cause`, `keep_on_reset` for registers only power-on clears).

## Phase C: Blocks

Per block (fan out with **swarm** when there are more than three new blocks):

1. Registers from the register summary table: name, offset, access, reset.
2. Fields from the per-register tables: bits, access (`rw`, `ro`, `wo`, `w1c`, `trigger` for write-1 self-clearing), reset, a one-line `doc` naming the source.
3. Map the document's access vocabulary: RW → rw; RO/R → ro; WO/W → wo; RW1C/W1C/"write 1 to clear" → w1c; W1S/"self-clearing"/"write 1 to start" → trigger; RC/"read to clear" → note it and use `assumed:` (no read-to-clear model yet).
4. Reserved bits: omit; they read as reset and ignore writes.
5. Then **model-ip** for `model` and `roles`.

## Phase D: Check

`eac validate` with no errors, `eac gen`, and a spot check of three random registers per block against the document by a fresh read. Report what you could not find as `assumed:` items.
