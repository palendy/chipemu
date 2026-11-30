# UART0 (0x4000_2000, IRQ1, OpenCores uart16550, board `EVK.md` Console)

- **What:** 16550 register set at a 4-byte stride: RBR/THR/DLL 0x00, IER/DLM 0x04, IIR/FCR 0x08, LCR 0x0C, MCR 0x10, LSR 0x14, MSR 0x18, SCR 0x1C.
- **Model:** built-in `ns16550` with `reg_shift: 2`, `ip/oc_uart16550.yaml` (no register list).
- **Board device:** the host console. In tests it is `emu.uart` (`expect`, `write`, `text`).
- **Firmware use:** `uart_init()`: LCR=0x80, DLL=27, DLM=0, LCR=0x03, IER=0. `putch()` polls LSR.THRE, then writes THR. No receive, no interrupt.
- **Baud:** clk / (16 * divisor) = 50 MHz / 432 = 115741 baud, +0.47 % from 115200 (`uart_regs.v:690-707`).
- **Proof:** `tests/test_1_console.py`: banner `RS3100 bring-up CHIPID=0x31000A01`; divisor, LCR and order of writes from the register trace. Cosim decodes the RTL's `uart0_tx` pin and compares the byte stream.
- **Gotchas:** the emulator prints with any divisor (even 0, where the RTL sends nothing) and LSR.THRE is always 1. The baud rate is proven only by the divisor check in `test_1_console`. IIR/FCR reset values and the UART interrupt are not exercised.
