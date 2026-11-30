---
name: triage
description: "Decide whether a failure on the emulator is an emulator/spec defect or a firmware defect, using the design source as judge, before anyone changes code. Use for /triage, a failing chipemu test, a hang, or a firmware-vs-emulator disagreement."
disable-model-invocation: true
---

# Triage

Open a todo list: Capture, Locate, Judge, Route.

## Capture

Rerun the failing case with `chipemu run --trace` (or the test with `CHIPEMU_TRACE=1`) and save the log to a file. For hangs, attach GDB (`chipemu debug`) and get the PC and the loop it spins in.

## Locate

Find the last register access before the behaviour diverges from what the firmware expects: the poll that never completes, the value that is wrong, the interrupt that never arrives. Note the block, register, field, the value read or written, and the firmware line (`addr2line` or GDB `info line`).

Check the boring causes first: `(unmodelled)` access, a role not bound (`chipemu validate` warnings), IRQ number convention, missing device in `devices.py` (NACK), wrong flash/RAM addresses (skipped segments in `chipemu flash`).

## Judge

Read what the source says that register does (**principle-emulator-or-firmware**):

| source says | emulator does | firmware expects | verdict |
|---|---|---|---|
| X | X | Y | firmware defect |
| X | Y | X | emulator/spec defect |
| silent / contradictory | — | — | open question; mark `assumed:` |

## Route

- Emulator/spec defect → fix the YAML (cite the source) or the model (**Extend the runtime**), regenerate, rerun.
- Firmware defect → **Firmware bug** playbook.
- Open question → record it with **show-me-your-work**, list it in the reply, change nothing.

**Output:** the verdict, the trace lines and source quote that decide it, and the route taken.
