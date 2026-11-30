# SYSCON (0x5000_0000, DS §4)

- **What:** CHIPID (RO, 0x2200_0001), PCLKDIV (RW, reset 1), RSTCAUSE (RO, POR=1).
- **Model:** `generic`, `ip/nx_syscon.yaml`. Registers hold values; no side effects.
- **Drive:** nothing to drive from the host. To test another CHIPID use an `overrides:` entry in a copy of chip.yaml, never the generated JSON.
- **Proof:** console line `CHIPID=0x22000001` (`tests/test_1_console.py`).
- **Gotchas:** PCLKDIV is stored but does not change the TICK rate or UART baud on the emulator. RSTCAUSE always reads POR.
