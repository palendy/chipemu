---
name: principle-prove-it-on-the-emulator
description: "Apply before declaring done. Run the real firmware on the real emulator and paste the output; a spec that validates, a build that links, or a self-report is not proof."
disable-model-invocation: true
---

# Prove It on the Emulator

Done means firmware ran and the check passed, with output to show it.

- Proof is `chipemu test` or `chipemu run` output, device state read back from `devices.py` objects, or a GDB session transcript. Paste the lines that show it.
- `chipemu validate` passing proves the YAML is consistent, not that the chip is right. `chipemu build` passing proves it links, not that it boots.
- A test that passes too easily (no device attached, timeout too long, assertion on a constant) gets suspected before it gets reported.
- Verdicts are VERIFIED, NOT VERIFIED or INCONCLUSIVE. Inconclusive is not a pass.
