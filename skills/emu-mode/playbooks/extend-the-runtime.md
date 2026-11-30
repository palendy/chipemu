### Extend the runtime

**You own the new behaviour model.** Needed when no model in `references/spec-format.md` fits and the firmware depends on the behaviour (a DMA, a watchdog that resets, a CRC engine, a FIFO with thresholds).

1. Write down the observable behaviour from the source: registers, what each write causes, what each read returns, interrupts, side effects on memory. Only what firmware can observe (**principle-model-what-firmware-observes**).
2. Prefer a general model over a chip-specific one: new roles that other IP of the same kind can bind (for example `wdt`: load, enable, kick, timeout_flag, reset_enable).
3. Implement in `runtime/qemu/chipemu-periph.c` (behaviour), `runtime/qemu/chipemu.h` and `runtime/qemu/chipemu-machine.c` (role names and model string), `chipemu/roles.py` (roles and required/recommended sets). Keep role order identical in C and Python; `scripts/check_plugin.py` checks it.
4. Rebuild QEMU (`chipemu setup-qemu --qemu-src <dir>`; incremental). Document the model in `references/spec-format.md`.
5. Prove it with a probe firmware or host test for every role, plus the existing examples still passing (`chipemu test` in `examples/firmware/*`).

**Reply:** the model and roles, the spec-format addition, probe and regression output.
