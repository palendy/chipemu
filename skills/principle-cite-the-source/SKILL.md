---
name: principle-cite-the-source
description: "Apply when writing or reviewing any value in a chip or IP YAML: address, size, offset, reset, access, bits, IRQ, clock, role. Every value traces to a source location or is marked assumed."
disable-model-invocation: true
---

# Cite the Source

A chip spec is only as trustworthy as its least-sourced value. Firmware engineers will believe the emulator, so an unmarked guess becomes a firmware bug on silicon.

- Every value carries its source: document + revision + section/table, RTL `file:line`, or IP-XACT element. Put it in `doc:` on the register/field, a YAML comment, or the IP file's `doc:` line when one section covers the block.
- No source → `assumed: "<value> because <reason>"`. The reason names what was inferred from what ("PCLK = HCLK because section 4 gives no divider").
- Reading a table is a source; recalling how "most UARTs" work is not.
- Two sources disagree → keep the newer one, cite both, and raise it (**interrogate-spec** when it matters).
- `chipemu gen` collects every `assumed:` into `model-report.md`. That list is the work queue for the design team, not a footnote.
