---
name: setup-chipemu
description: Set up chipemu on this machine (CLI, QEMU with the chipemu machine, Arm toolchains) and choose which models chipemu's agents use per role. Writes ~/.claude/rules/chipemu.md and ~/.chipemu/config.json. Use for /setup-chipemu, "chipemu doesn't run", "configure chipemu", or a missing QEMU/toolchain.
---

# Setup chipemu

## 1. CLI

`chipemu --help` works, or `pip install -e <plugin-root>` (plugin root = two folders above this file). Python 3.9+ and PyYAML.

## 2. Doctor

Run `chipemu doctor`. It reports the CLI version, the QEMU binary and whether it has the `chipemu` machine, the toolchains it finds (arm-none-eabi-gcc, aarch64 gcc, armclang, armcc, armlink, fromelf) and a GDB. Fix in this order.

## 3. QEMU (once per machine)

No QEMU with the `chipemu` machine:

- Linux: QEMU 8.2.x source (`apt-get source qemu` on Ubuntu 24.04, or the 8.2 release tarball), build deps (`ninja-build meson libglib2.0-dev libpixman-1-dev libfdt-dev flex bison python3-venv pkg-config`), then `chipemu setup-qemu --qemu-src <dir>`. About 10 minutes on 4 cores; incremental after that.
- Windows: build under MSYS2 UCRT64 with the same `runtime/qemu/install.sh` + configure flags (`--target-list=aarch64-softmmu --without-default-features --disable-docs --disable-werror --disable-install-blobs`), then set `qemu` in `%USERPROFILE%\.chipemu\config.json`. Not yet verified; say so.
- A team: build once, share the binary path, and set `CHIPEMU_QEMU` per machine.

## 4. Toolchains

Ask which compiler the firmware team ships with. `gcc` is the default and works without a licence. For `armclang` or `armcc`, record the `bin` directory (`toolchain_path`) and confirm `armlink --vsn` runs and the licence is reachable. `armcc` (Arm Compiler 5) cannot build AArch64.

## 5. Models per role

Detect the `model` and `effort` values the `Agent` tool accepts. Offer a budget: `large — xhigh`, `medium — high`, `small — medium`. Apply it to these defaults (lower each effort one step per budget step):

```
# chipemu role models. Delete a line to fall back to the default.
# budget: large (xhigh)
spec extraction: opus xhigh
modelling and code: opus xhigh
swarm workers: opus high
interrogate reviewers: fable high, opus high, inherit-parent
```

Show the table, let the user change roles, then write `~/.claude/rules/chipemu.md` (no frontmatter; overwrite the whole file so reruns are idempotent).

## 6. Confirm

Run `chipemu doctor` again and paste it. Offer once: "want a project skill for your chip? `/chipemu:create-chip-skill`".
