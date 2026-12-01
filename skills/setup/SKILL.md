---
name: setup
description: Set up EAC on this machine (CLI, QEMU with the `eac` machine, Arm toolchains) and choose which models EAC's agents use per role. Writes ~/.claude/rules/eac.md and ~/.eac/config.json. Use for /setup, "EAC doesn't run", "configure EAC", or a missing QEMU/toolchain.
---

# Setup EAC

## 1. CLI

`eac --help` works, or `pip install -e <plugin-root>` (plugin root = two folders above this file). Python 3.9+ and PyYAML.

## 2. Doctor

Run `eac doctor`. It reports the CLI version, the QEMU binary and whether it has the `eac` machine, the toolchains it finds (arm-none-eabi-gcc, aarch64 gcc, armclang, armcc, armlink, fromelf) and a GDB. Fix in this order.

## 3. QEMU (once per machine)

No QEMU with the `eac` machine:

- Linux: QEMU 8.2.x source (`apt-get source qemu` on Ubuntu 24.04, or the 8.2 release tarball; not Debian's bare `+ds.orig` tarball, which lacks pc-bios files), build deps (`ninja-build meson libglib2.0-dev libpixman-1-dev libfdt-dev flex bison python3-venv pkg-config`), then `eac setup-qemu --qemu-src <dir>`. About 10 minutes on 4 cores; incremental after that. `setup-qemu` checks the build tools and the Python packages QEMU's configure needs (distlib, meson) and installs them or uses the system Python when eac lives in a venv.
- Windows: build under MSYS2 MINGW64 with the same `runtime/qemu/install.sh` + configure flags (`--target-list=aarch64-softmmu --without-default-features --disable-docs --disable-werror --disable-install-blobs`), then set `qemu` in `%USERPROFILE%\.eac\config.json`. `.github/workflows/ci.yml` (job `windows`) is the tested recipe: it builds QEMU this way and runs the Cortex-M examples.
- A team: build once, share the binary path, and set `EAC_QEMU` per machine.

## 4. Toolchains

Ask which compiler the firmware team ships with. `gcc` is the default and works without a licence. For `armclang` or `armcc`, record the `bin` directory (`toolchain_path`) and confirm `armlink --vsn` runs and the licence is reachable. `armcc` (Arm Compiler 5) cannot build AArch64.

## 4b. RTL simulation (only for `eac cosim`)

`pip install cocotb==1.9.2` (it loads libpython: on Debian/Ubuntu also `apt-get install python3-dev`) and Icarus Verilog 11+ (`apt-get install iverilog`; Windows: MSYS2 `mingw-w64-x86_64-iverilog`). Verilator 5 is optional (`--sim verilator`). `eac doctor` shows both.

## 5. Models per role

Detect the `model` and `effort` values the `Agent` tool accepts. Offer a budget: `large — xhigh`, `medium — high`, `small — medium`. Apply it to these defaults (lower each effort one step per budget step):

```
# eac role models. Delete a line to fall back to the default.
# budget: large (xhigh)
spec extraction: opus xhigh
modelling and code: opus xhigh
swarm workers: opus high
interrogate reviewers: fable high, opus high, inherit-parent
```

Show the table, let the user change roles, then write `~/.claude/rules/eac.md` (no frontmatter; overwrite the whole file so reruns are idempotent).

## 6. Confirm

Run `eac doctor` again and paste it. Offer once: "want a project skill for your chip? `/eac:create-chip-skill`".
