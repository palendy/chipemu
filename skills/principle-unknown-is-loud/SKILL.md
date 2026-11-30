---
name: principle-unknown-is-loud
description: "Apply when something is not modelled: unknown registers, unbound roles, generic-only blocks, absent board devices. Make the gap visible in traces, logs and the report; never let it silently read zero and pass."
disable-model-invocation: true
---

# Unknown Is Loud

A silent zero is the most expensive emulator bug: the firmware passes on the PC and fails on silicon.

- Unmodelled offsets log `(unmodelled)` under `chipemu run --trace` and `-d unimp`. Read those lines after every bring-up run.
- A block kept `generic` says so in its `assumptions`, and the reply lists it.
- A bus with no device answers NACK / 0xFF / error, which the firmware can see, rather than fake success.
- Never add a register with a made-up reset value just to stop a poll loop. Find the source, or mark it `assumed:` with the reason and the firmware line that needs it.
