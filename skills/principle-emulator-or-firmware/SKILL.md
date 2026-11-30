---
name: principle-emulator-or-firmware
description: "Apply when a test fails or firmware misbehaves on the emulator. Decide which side is wrong, with the spec source as judge, before changing either."
disable-model-invocation: true
---

# Emulator or Firmware

Two pieces of code can be wrong, and only one of them ships on silicon.

- Judge with the source: what does the design document, RTL or IP-XACT say the register does? The side that disagrees with the source is wrong.
- Emulator wrong → fix the spec or the model (with the source), never the firmware.
- Firmware wrong → fix the firmware, never teach the emulator its habit.
- Source silent or contradictory → it is a question for the design team. Record it, mark `assumed:`, and do not "fix" either side to make the test green.
- **triage** is the procedure.
