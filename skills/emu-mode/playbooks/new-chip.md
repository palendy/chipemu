### New chip

**You own the spec. Plan, extract, verify.** Delegate per-IP extraction; keep the chip-level facts (core, memory map, interrupt table, clocks) yourself.

1. Inventory the inputs: design documents, IP specs, IP-XACT, RTL, existing headers. Write the list with versions into `chip.docs`. Missing core facts (core type, memory map, interrupt table) are the first `assumed:` items, not questions.
2. Chip level: write `chip`, `cpu`, `memory` and the peripheral instance list (name, base, size, irq) from the memory map and interrupt table per **spec-from-docs** or **spec-from-rtl**. Check the IRQ numbering convention (NVIC IRQn vs GIC INTID) against the table header, not by guess.
3. IP level: one `ip/<name>.yaml` per distinct block. Already in the project's IP library → reuse it (**principle-reuse-the-ip**). Several new blocks → **swarm** with one worker per block, each running **spec-from-docs** / **spec-from-rtl** and then **model-ip**.
4. `eac validate` until there are no errors. `eac gen`. Read `model-report.md`.
5. Audit: spawn `eac:spec-auditor` on the chip and every new IP file. Fix every WRONG and UNCITED row. Contested readings → **interrogate-spec**.
6. Bring-up check (**principle-bring-up-one-block-at-a-time**): copy `examples/firmware/<demo closest to this core>` as a smoke firmware, point its `eac.yaml` at the new chip, port `platform.c` (console UART, interrupt controller) and run `eac build && eac test`. Console first, then timer IRQ, then one peripheral at a time. The operator's real firmware goes through **Firmware bring-up** afterwards.
7. RTL in the inputs → write the `rtl:` section and run the **RTL cross-check** playbook on the smoke tests. Every DIFF is fixed or carries an `assumptions` line before the chip is called modelled.
8. **create-chip-skill** for the chip.
9. Log the spec decisions with **show-me-your-work**.

**Reply:** what the emulator models (table from `model-report.md`), the smoke-test output, the open `assumed:` list grouped by who can answer it (design team, IP vendor, RTL owner), and the next playbook to run.
