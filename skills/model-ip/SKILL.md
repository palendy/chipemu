---
name: model-ip
description: "Choose the chipemu behaviour model (uart, timer, gpio, i2c, spi, mmc, pl011, host, generic) for an IP block and bind its roles to the block's registers and fields. Use for /model-ip or when a playbook needs a block's behaviour decided."
disable-model-invocation: true
---

# Model an IP block

The registers say what exists; the model says what happens. Decide it from the block's documented behaviour, not its name.

1. Write the block's observable behaviour in three to six lines: what a write to each control register causes, what status bits mean, when the interrupt fires (**principle-model-what-firmware-observes**).
2. Match against the model table in `../emu-mode/references/spec-format.md`. A standard Arm IP with an existing emulator model (PL011) uses that model and no register list.
3. Read the polarity of every one-bit role you bind. A bit that means the opposite of its role binds inverted with `!`: ONESHOT → `periodic: "!CTRL.ONESHOT"`, TX busy → `tx_ready: "!STAT.TXBUSY"` (or `busy: STAT.TXBUSY`). Never bind such a bit plainly, and never leave it unbound when `!` fits. Only flag and enable roles can be inverted (`INVERTIBLE_ROLES` in `chipemu/roles.py`).
4. Bind every required role and every recommended role the block supports. Reference forms: `REG`, `REG.FIELD`, `REG[7:0]`, `!REG.FIELD` (one bit, inverted). Action bits must be `access: trigger`; status flags the firmware clears by writing 1 must be `w1c`.
5. A behaviour the model lacks:
   - firmware does not depend on it → keep the closest model, add an `assumptions` line naming what is missing;
   - the gap is a status bit that follows a control bit (clock ready, reset done) → `mirrors`; an extra interrupt condition → `irq_sources`; write-0-to-clear flags → `access: w0c`;
   - firmware depends on a state machine roles cannot express (an event-driven I2C, an edge-detecting EXTI) → `model: host` with a Python model (see `chipemu/host/models/stm32.py`), no emulator rebuild;
   - many chips will need the same behaviour → **Extend the runtime** playbook;
   - nothing fits at all → `generic` with an `assumptions` line (**principle-unknown-is-loud**).
6. `chipemu validate` shows no missing required roles; warnings about recommended roles are answered with a binding or an `assumptions` line.

**Output:** model, role table (role → register.field → source), and what is not modelled.
