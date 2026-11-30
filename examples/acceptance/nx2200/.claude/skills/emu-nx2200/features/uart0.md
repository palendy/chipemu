# UART0 (0x5000_1000, DS §5)

- **What:** debug console (DS §9). CTRL (EN, RXIE), STAT (TXBUSY, RXAVAIL), TXD, RXD, BAUD.
- **Model:** `uart`, `ip/nx_uart.yaml`. Roles: tx_data=TXD.DATA, rx_data=RXD.DATA, rx_valid=STAT.RXAVAIL, rx_irq_en=CTRL.RXIE. `tx_ready` is deliberately unbound (TXBUSY is busy-high).
- **Board device:** the host console. In tests: `emu.uart.expect(regex, timeout)`, `emu.uart.write(bytes)`, `emu.uart.text`.
- **Proof:** `NX2200 bring-up` then `CHIPID=0x22000001` (`tests/test_1_console.py`); BAUD write of 277 (32 MHz / 115200) in `tests/test_4_trace.py`.
- **Gotchas:** IRQn 10 is assumed (DS §3 says 10, DS §5 says line 9). TXBUSY always reads 0. EN and BAUD are not enforced. RX is a 16-byte FIFO here, one byte in the datasheet. The firmware does not read RX yet.
