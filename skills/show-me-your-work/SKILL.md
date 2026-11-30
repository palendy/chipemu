---
name: show-me-your-work
description: "Keep a reviewable decision trail for spec and emulator work: a TSV with one row per decision (what, why, source, result). Use for /show-me-your-work, unattended runs, spec revisions, silicon correlation, or anything a human audits later."
disable-model-invocation: true
---

# Show me your work

Adapted from pstack. Keep one log per run, `decisions.tsv` next to the chip.yaml (copy `references/decision-log-template.tsv`).

Columns, one line per cell:

- `ts` ISO 8601.
- `phase` playbook step or block name.
- `decision` what was chosen, one line ("I2C0 irq = 3").
- `why` plain words ("interrupt table row I2C0").
- `evidence` a pointer: `design-doc.md §3 table`, `rtl/soc_top.sv:212`, `chipemu test` log path, commit SHA.
- `result` `validated`, `test green`, `assumed`, `reverted`, `open`.

Write rows as decisions land, not at the end. Commit the log with the spec when a reviewer needs it.
