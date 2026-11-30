---
name: create-chip-skill
description: "Generate a project-local skill (.claude/skills/emu-<chip>/) that tells any agent how to launch, check, drive and observe this chip's emulator and firmware, with a per-peripheral feature map. Use for /create-chip-skill or after a new chip is modelled."
disable-model-invocation: true
---

# Create a chip skill

Adapted from pstack's create-verification-skill. The output is read cold by an agent mid-task, so every command must be real and proven.

## 1. Interview the project, not the user

From the repository: chip.yaml path, firmware projects (`chipemu.yaml` files), toolchain, `devices.py`, existing tests, where the console prints its banner, the shell commands the firmware accepts, and which peripherals the firmware uses.

## 2. Generate `.claude/skills/emu-<chip>/SKILL.md`

Frontmatter: `name: emu-<chip>` and a description naming the chip, the firmware, and when to use it. Sections, each filled from step 1:

- **Launch:** `chipemu build`, `chipemu flash`, `chipemu run` with the exact project path; the banner that means ready.
- **Doctor:** `chipemu doctor` plus `chipemu validate <chip.yaml>`.
- **Drive:** console commands, GPIO inputs, device state to set in `devices.py`, and a minimal `Emulator(...)` snippet for host tests.
- **Evidence:** what to paste (console lines, device state asserts, GDB transcript), where logs go.
- **Cleanup:** emulator processes are children of the test; no global kills. Device images under `build/` may be deleted; evidence logs may not.
- **Gotchas:** open `assumed:` items from `model-report.md` that affect firmware behaviour.

## 3. Seed the feature map

`.claude/skills/emu-<chip>/features/README.md` plus one file per peripheral the firmware uses: what it is, which registers/roles are modelled, which board device answers it, how to drive it from a host test, what observable end state proves it works, gotchas.

## 4. Prove it

Follow the generated skill end to end once: doctor, launch, drive one feature, capture evidence, clean up, confirm the evidence survived. Fix and repeat until it passes. An unexecuted skill is a draft.
