---
description: Build, download and run firmware on the emulated chip, then report
argument-hint: [firmware project dir]
---
Use the chip-emulator skill. In the firmware project ($ARGUMENTS or the current
directory): run `chipemu build`, `chipemu flash`, then `chipemu test` if tests
exist, otherwise `chipemu run --timeout 10`. Summarise the console output and
any failures. If something fails, rerun with `--trace` and point to the first
unmodelled or unexpected register access.
