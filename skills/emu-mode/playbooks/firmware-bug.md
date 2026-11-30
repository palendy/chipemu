### Firmware bug

**You own the root cause.** Every shipped line traces to evidence from a run.

1. Reproduce on the emulator with a host test (`tests/test_<bug>.py`) that fails the way the operator describes. If it does not reproduce, drive the inputs (UART, GPIO, device responses in `devices.py`, fault injection) until it does; say what was needed.
2. **triage**: is the emulator modelling the chip correctly for this path? Decide with the spec source before reading the firmware for the bug.
3. Binary-search the cause: `chipemu debug` + GDB breakpoints, `--trace` around the failing access, host-device logs. Each step rules out a hypothesis with output.
4. Fix in the firmware. Smallest change the evidence supports.
5. The repro test now passes and every other `chipemu test` stays green. Commit the failing test before the fix.

**Reply:** what was broken, root cause with the evidence that proved it, the fix, failing-then-passing test output.
