### Investigation

**You own the answer. Read only.**

Questions like "what registers does this firmware touch that we don't model?", "how does the emulator handle W1C?", "which IRQ does I2C0 raise on the A-chip?".

1. Answer from the artifacts: spec YAML, `model-report.md`, `chipemu run --trace` output, runtime source (`runtime/qemu/`), firmware source. Cite `file:line` or trace lines.
2. Throughput: one line, `n/a, read-only investigation`.
3. No spec, firmware or runtime edits. If the answer shows a defect, say which playbook fixes it.

**Reply:** the answer with citations; for decisions, a short options table with your recommendation.
