---
description: Create a chip emulator from design docs, IP-XACT or RTL
argument-hint: <paths to datasheet / register map / IP-XACT / RTL>
---
Use the chip-emulator skill. Inputs: $ARGUMENTS

1. Read the inputs and write `chip.yaml` plus one `ip/<name>.yaml` per IP block
   (use `chipemu import-ipxact` / `chipemu rtl-scan` where they apply).
2. Run `chipemu validate` until there are no errors, then `chipemu gen`.
3. Show me the assumptions from `build/model-report.md` and ask what to correct.
4. If I have firmware, set up `chipemu.yaml`, `devices.py` and a boot test from
   the examples and run it; otherwise offer the example firmware as a smoke test.
