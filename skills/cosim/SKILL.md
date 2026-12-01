---
name: cosim
description: "Check the emulator against the chip's RTL: record firmware tests with `eac test --record`, replay them into an RTL simulation with `eac cosim` (cocotb + Icarus/Verilator), and resolve every difference. Use for /cosim, when RTL exists for a modelled block, or before trusting emulator results for tape-out decisions."
disable-model-invocation: true
---

# Check the emulator against the RTL

The emulator is only as good as its model. When RTL exists, the same firmware run is replayed into it: every register write is applied on the RTL bus, every read is compared, interrupt lines and GPIO pins must follow, and bit-level I2C/SPI/UART models on the RTL's pins must see exactly the bus transactions the board devices saw. Open a todo list: Wire, Record, Replay, Resolve, Lock in.

## Wire

1. Find the module whose bus port the CPU drives (the peripheral subsystem, not the CPU top: the CPU is not simulated). Its file list goes in `rtl.files`; fetch third-party IP first.
2. Write the `rtl:` section of chip.yaml (`../emu-mode/references/spec-format.md`, "RTL section"): clock port and frequency, reset ports and active levels, bus protocol and base, one IRQ line per peripheral, and pins for every UART, I2C, SPI and GPIO the tests use. Cite `file:line` for each port like any other spec value.
3. Firmware that uses a software reset (`system_reset` in chip.yaml): the recording marks the reset, and the RTL must reset itself there. If the subsystem takes its reset as an input and the reset generator sits in the CPU top, write a small simulation-only wrapper (subsystem + a copy of the reset generator, CPU-side requests tied off) under `cosim/`, list it in `rtl.files` and make it `rtl.top`. Never edit the chip RTL for this.
4. Nothing to run yet? `eac doctor` must list cocotb and a simulator (setup step 4b).

## Record

`eac test --record` (QEMU or Renode backend) writes `build/eac/cosim/traces/<test>.jsonl` per test. Record the regression suite that already passes; cosim checks the emulator, the tests check the firmware.

## Replay

`eac cosim [--sim icarus|verilator] [-k NAME]`. Per test it prints MATCH or DIFF and writes `build/eac/cosim/<test>.md`: mismatches, the registers where the RTL took time (the emulator is instant), and interrupt periods on both sides. Icarus runs about 20k cycles/s here: a 25 ms test takes a few minutes. Polling loops are folded, so the RTL only re-reads where the value changes.

## Resolve

Every DIFF row is one of three things. Decide which before changing anything (**principle-emulator-or-firmware**, with the RTL as the judge):

| finding | fix |
|---|---|
| The emulator lacks a bit or behaviour the RTL has (a BUSY bit, a flag cleared by a bus event) | model it: a role, an option, `mirrors`, `clears` (**model-ip**), or the **Extend the runtime** playbook |
| The firmware relies on something the RTL does not do (reads a status after the event that clears it) | fix the firmware; then make the emulator behave like the RTL so the old firmware fails on the emulator too |
| The RTL is wrong against the design document | raise it with the RTL owner, citing both (**interrogate-spec**); do not bend the model |

Timing rows ("Where the RTL took time") are not mismatches. They tell the firmware team which polls are real waits on silicon. An interrupt period that differs is a clock or prescaler error in the spec.

Bits the RTL never shows are reported once per register; later reads that differ only in those bits are counted, not repeated.

## Lock in

Rerun `eac test` on QEMU and Renode and `eac cosim` until every test reports MATCH, or every remaining row has an `assumptions` line saying why. Paste the MATCH lines (**principle-prove-it-on-the-emulator**). Add the cosim run to the regression suite.

**Output:** the MATCH/DIFF lines, each difference with its class and fix, and the model changes (role, option, `file:line`).
