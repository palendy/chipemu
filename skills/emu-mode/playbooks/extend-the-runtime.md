### Extend the runtime

**You own the new behaviour model.** Needed when no model in `references/spec-format.md` fits and the firmware depends on the behaviour (a DMA, a watchdog that resets, a CRC engine, a FIFO with thresholds).

1. Write down the observable behaviour from the source: registers, what each write causes, what each read returns, interrupts, side effects on memory. Only what firmware can observe (**principle-model-what-firmware-observes**).
2. First choice: a `host` model in Python (`chipemu/host/models/`, subclass `HostPeripheral`). No emulator rebuild, runs on QEMU and Renode alike, reads its registers from the spec. Use it for vendor-specific state machines (`stm32.py` has an I2C v1 master and an EXTI fed by PC button presses).
3. Only when many chips need the behaviour, or the per-access socket round trip is too slow: a general built-in model with new roles that other IP of the same kind can bind (for example `wdt`: load, enable, kick, timeout_flag, reset_enable). Implement it in both runtimes: `runtime/qemu/chipemu-periph.c` (+ `chipemu.h`, `chipemu-machine.c` role names) and `runtime/renode/ChipEmuPeriph.cs`, plus `chipemu/roles.py`. Keep role order identical in all three; `scripts/check_plugin.py` checks it.
4. Rebuild QEMU (`chipemu setup-qemu --qemu-src <dir>`; incremental). Renode recompiles the C# file on the next run. Document the model in `references/spec-format.md`.
5. Prove it with a probe firmware or host test for every role, plus the existing examples still passing on both emulators (`chipemu test --backend qemu` and `--backend renode` in `examples/firmware/*`).

**Reply:** the model and roles, the spec-format addition, probe and regression output.
