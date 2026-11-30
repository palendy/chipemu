### Add an IP block

**You own the model choice.** One block, one IP file, one proof.

1. Find every source for the block: IP spec section, IP-XACT, RTL register file, vendor header. Note which is newest.
2. Extract registers per **spec-from-docs** / **spec-from-rtl** (or `chipemu import-ipxact`). Every field carries its source.
3. **model-ip**: choose the behaviour model and bind roles. If no model fits and the firmware depends on the behaviour, switch to **Extend the runtime**; otherwise `generic` plus an `assumptions` line saying what is not modelled.
4. Add the instance to each chip that has it (base, irq, clock, overrides only). `chipemu validate && chipemu gen`.
5. Prove it: a probe in the smoke firmware (or a host test) that exercises the block's observable behaviour — read the ID/reset values, write and read back, trigger the interrupt, run one transaction against a **board-device** model. Paste the output.
6. Spawn `chipemu:spec-auditor` on the new IP file.

**Reply:** the block, model and roles chosen and why (cite the deciding source line), probe output, assumptions.
