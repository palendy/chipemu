### Regression suite

**You own coverage, not test count.**

1. List the firmware's features from its own docs or command set, and the chip blocks each one exercises.
2. One host test per feature: drive it through UART, GPIO or device models and assert on observable state (device memory, GPIO history, console output). No assertions on emulator internals.
3. Add fault-injection tests per **board-device** for every error path the firmware claims to handle.
4. Make `chipemu test` the single command; time it; keep each test independent (fresh `Emulator`, fresh device objects).
5. CI recipe: build QEMU once (`chipemu setup-qemu`) and cache it; then `chipemu build && chipemu test` per commit.

**Reply:** feature-to-test table, total runtime, gaps.
