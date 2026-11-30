# Extracting a register map from RTL

1. `chipemu rtl-scan <files>` lists offsets from `localparam ADDR_*`, `` `define *_OFFSET ``
   and read-mux `case` items. Treat it as a checklist, not the answer.
2. Find the bus slave (APB/AHB/AXI-Lite) register block. For each register, read:
   - **write decode** (`if (pwrite && paddr == X) reg <= pwdata[..]`): writable bits -> `rw`
   - **read mux** (`case (paddr) X: prdata = ...`): readable bits; read-only if never written -> `ro`
   - **W1C**: `if (pwdata[n]) flag <= 0` -> `w1c`; sticky set by hardware events
   - **self-clearing / pulse**: written bit generates a one-cycle strobe -> `trigger`
   - **reset values**: the `if (!rst_n)` branch
   - **interrupt wiring**: `assign irq = status & enable` -> map to roles `irq_flag`/`irq_en` (or `done`/`irq_en`)
3. Behaviour beyond registers (FIFOs, counters, state machines) decides the `model`.
   A down-counter with reload and IRQ at zero = `timer`; a shift register on SCLK/MOSI = `spi`.
4. Top-level SoC RTL (interconnect address decoder, interrupt concatenation into the
   NVIC/GIC) gives `base` and `irq` per instance. Check whether interrupt bit 0 of the
   concatenation is IRQ0 (M) or SPI0 = INTID 32 (A).
5. Mark everything inferred rather than read as `assumed:`.
