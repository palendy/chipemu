# SPI0 (0x4000_4000, IRQ3, OpenCores simple_spi, board `EVK.md` SPI0)

- **What:** SPCR 0x00 (SPIE 7, SPE 6, MSTR 4 always 1, CPOL 3, CPHA 2, SPR 1:0; reset 0x10), SPSR 0x04 (SPIF 7 w1c, WCOL 6 w1c, WFFULL 3, WFEMPTY 2, RFFULL 1, RFEMPTY 0; reset 0x05), SPDR 0x08, SPER 0x0C (ICNT 7:6, SPRE 1:0).
- **Model:** `spi`, `ip/oc_simple_spi.yaml`. `rx_valid: "!SPSR.RFEMPTY"`, `done: SPSR.SPIF`, `irq_en: SPCR.SPIE`. No `cs` role: the block has no chip select.
- **Board device:** `W25Q128JV` in `devices.py` (JEDEC EF 40 18; `jedec`, `log`, `selects`, `unselected_xfers`). CS# comes from GPIO0[8] through `EvkGpio.on_out`; with CS# high the flash ignores bytes and MISO reads 0xFF.
- **Firmware use:** `spi_init()`: SPER=0, SPCR=SPE|SPR 2 (mode 0, SCK = clk/8 = 6.25 MHz). `spi_xfer()`: write SPDR, poll SPSR.RFEMPTY = 0, read SPDR, write SPSR=0x80. `flash_jedec_id()`: CS# low, 0x9F, three bytes, CS# high.
- **Proof:** `tests/test_5_flash.py`: console `JEDEC EF4018 OK`, flash saw one command 0x9F, CS# low once, no byte with CS# high; another ID prints `UNEXPECTED`. Cosim checks the four MOSI bytes on the RTL pins.
- **Gotchas:** one byte at a time only: the RTL's 4-entry FIFOs are not modelled. SPE = 0 stops the RTL, not the emulator. SCK ratio comes from the code table (`simple_spi_top.v:236-247`), whose comments are wrong for four entries. `flash_select()` does a read-modify-write of GPIO0.OUT: call it only while the TIMER0 interrupt is off, or mask interrupts.
