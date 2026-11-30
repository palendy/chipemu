### Firmware bring-up

**You own getting the operator's firmware to run unmodified on the emulator.** Changes to the firmware are a last resort and each one needs a reason the operator would accept on silicon too.

1. Read the firmware's build system. Write `chipemu.yaml`: chip, toolchain (`gcc`, `armclang`, `armcc`), toolchain_path, build command, firmware output path. Prefer driving its existing Makefile/CMake/Keil project; pass `CHIP_INC` only if the firmware wants the generated header.
2. `chipemu build`. Toolchain missing → **setup-chipemu**. Do not swap toolchains silently: if you build with GCC in place of armcc, say so in the reply.
3. `chipemu flash` (or `--load elf` for images linked to RAM). Check the skipped-segment notes: a segment outside flash means the link map and the chip's memory map disagree — fix the spec or report it, not the linker script.
4. `chipemu run --trace` and read from reset: vector fetch, clock/PLL setup polling loops, first console output. A poll loop on a status bit is the usual hang: find the register, check its spec and model, fix the spec/model with a source, or mark it `assumed:` with the value the firmware expects.
5. Write `devices.py` for what the board has (**board-device**) and a first `tests/test_boot.py` that waits for the firmware's own banner.
6. Repeat 4 per subsystem the firmware touches (**principle-bring-up-one-block-at-a-time**). Every `(unmodelled)` trace line is either modelled, marked, or listed in the reply.

**Reply:** what runs (pasted console), what the firmware touched that the emulator does not model, every spec change made and its source, and any firmware change with its justification.
