### Firmware bring-up

**You own getting the operator's firmware to run unmodified on the emulator.** Changes to the firmware are a last resort and each one needs a reason the operator would accept on silicon too.

1. Read the firmware's build system. Write `eac.yaml`: chip, toolchain (`gcc`, `armclang`, `armcc`), toolchain_path, build command, firmware output path. Prefer driving its existing Makefile/CMake/Keil project; pass `CHIP_INC` only if the firmware wants the generated header.
2. `eac build`. Toolchain missing → **setup** (`eac build` names the missing binary). Do not swap toolchains silently: if you build with GCC in place of armcc, say so in the reply. `eac build` fails when the image was not built by the toolchain asked for (its `.comment` section), which catches a Makefile that ignores `TOOLCHAIN`.
   No build system yet, or one that only knows GCC → write the Makefile on eac's shared rules: set `ARCH CPU SRCS LDSCRIPT SCATTER ENTRY KEEP` and `include $(EAC_MK)`; `eac new-fw` shows the shape. Startup code needs both branches: `#if defined(__ARMCC_VERSION)` → stack from `Image$$ARM_LIB_STACK$$ZI$$Limit` and `__main()`; else the GNU linker symbols.
3. `eac flash` (or `--load elf` for images linked to RAM). Check the skipped-segment notes: a segment outside flash means the link map and the chip's memory map disagree — fix the spec or report it, not the linker script.
4. `eac run --trace` and read from reset: vector fetch, clock/PLL setup polling loops, first console output. A poll loop on a status bit is the usual hang: find the register, check its spec and model, fix the spec/model with a source, or mark it `assumed:` with the value the firmware expects.
5. Write `devices.py` for what the board has (**board-device**) and a first `tests/test_boot.py` that waits for the firmware's own banner.
6. Repeat 4 per subsystem the firmware touches (**principle-bring-up-one-block-at-a-time**). Every `(unmodelled)` trace line is either modelled, marked, or listed in the reply.

**Reply:** what runs (pasted console), what the firmware touched that the emulator does not model, every spec change made and its source, and any firmware change with its justification.
