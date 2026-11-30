---
name: principle-bring-up-one-block-at-a-time
description: "Apply to a new chip, new firmware, or a large spec change. Boot, console, timer interrupt, then one peripheral per step, each ending in a passing check before the next starts."
disable-model-invocation: true
---

# Bring Up One Block at a Time

Board bring-up order works for emulators too, because each step makes the next one debuggable.

1. Reset and vector fetch (GDB at reset, first instructions execute from the boot region).
2. Console UART: first banner.
3. Interrupt controller + timer: one interrupt delivered and acknowledged.
4. Then one peripheral per step, each with its own test.

Do not debug I2C while the console is unproven. A step's check stays in the suite so later steps cannot break it unnoticed.
