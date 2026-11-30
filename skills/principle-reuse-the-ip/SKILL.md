---
name: principle-reuse-the-ip
description: "Apply when a block appears on more than one chip or more than once on a chip. One IP file holds registers, model and roles; instances set only base, size, irq, clock and overrides."
disable-model-invocation: true
---

# Reuse the IP

Fabless chips are mostly reused IP. Model each block once.

- `ip/<block>.yaml` holds registers, fields, `model`, `roles`, and IP-level `assumptions`.
- A chip instance gives `name`, `ip`, `base`, `size`, `irq`, `clock_hz`, and `overrides` for per-chip resets (chip ID, strap values). Nothing else.
- An IP version change is a new file or a reviewed edit to the shared one; check every chip that references it (`rg "ip: .*<block>"`) and rerun their tests.
- Drivers written against the IP-level header macros (`<IP>_<REG>_OFFSET`) work on every chip that reuses the block.
