### RTL cross-check

Use when the chip's RTL exists (all of it or some blocks) and the firmware already passes on the emulator.

1. Restate the goal: which tests, which RTL top, and "every test MATCH in `eac cosim`".
2. **cosim** Wire: write the `rtl:` section with `file:line` for every port.
3. `eac test --record`; paste the pass lines.
4. `eac cosim`; paste the MATCH/DIFF lines.
5. For each DIFF row: classify (emulator gap, firmware assumption, RTL bug) and fix that side only. A firmware fix comes with an emulator fix that makes the old firmware fail on the emulator.
6. Rerun tests on QEMU and Renode, then cosim, until MATCH.
7. Report: each difference, its class, the fix, and the timing table for the firmware team.

Done when every recorded test reports MATCH, or each remaining row has an `assumptions` line.
