---
name: principle-model-what-firmware-observes
description: "Apply when deciding how deep to model a block. Model register-visible behaviour and bus transactions; stop when firmware-observable behaviour matches. No gates, no cycle timing, no internal state firmware cannot read."
disable-model-invocation: true
---

# Model What Firmware Observes

The emulator is for firmware, so the firmware's view is the spec of the model.

- Observable: register values after reset and after each access, side effects of writes (start a transfer, clear a flag), interrupts, data that reaches memory or the bus, status bits the firmware polls.
- Not observable, so not modelled: pipeline stages, clock-domain crossings, exact cycle counts, internal FSM states with no status bit.
- Timing the firmware does observe (a busy bit that must be seen set, a timeout path) is modelled explicitly and marked; otherwise transfers complete instantly and `busy` reads 0.
- When a firmware path depends on unmodelled behaviour, that is the trigger for the **Extend the runtime** playbook, not for a firmware workaround.
