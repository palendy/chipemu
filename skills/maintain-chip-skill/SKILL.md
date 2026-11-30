---
name: maintain-chip-skill
description: "Keep a project's emu-<chip> skill and feature map honest after spec revisions, firmware changes or model changes: diff, re-drive every feature, fix the map. Use for /maintain-chip-skill or at the end of the Spec revision playbook."
disable-model-invocation: true
---

# Maintain a chip skill

Outcome is one of `clean`, `changed` (map/skill corrections made), or `blocked` (say what blocked it).

Edit only `.claude/skills/emu-<chip>/`. A feature the map describes that the firmware or emulator no longer does is either map drift (fix the map) or a regression (report it; do not paper over it).

1. `chipemu diff <old> <new>` for the spec, and `git log` for firmware and `devices.py` since the skill's last update.
2. Index hygiene: every peripheral the firmware uses has a feature file; no stale ones.
3. Live pass: one run that drives every feature per its file. Record pass/fail per feature with evidence.
4. Fix the map and the Gotchas (closed and new `assumed:` items). Note the spec revision the skill now matches at the top of `features/README.md`.
