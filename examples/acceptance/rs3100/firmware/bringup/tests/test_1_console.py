"""Step 1: boot banner with the CHIPID value on UART0 at 115200 baud."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from helpers import CLK_HZ, boot, reads, trace_lines, writes

CHIP_ID = 0x31000A01    # rtl/rs3100_sysctrl.v:12 parameter CHIP_ID


def test_banner_with_chipid(project):
    with boot(project) as emu:
        m = emu.uart.expect(r"RS3100 bring-up CHIPID=0x([0-9A-F]{8})\r\n", timeout=10)
    assert int(m.group(1), 16) == CHIP_ID, f"banner shows {m.group(0)!r}"
    assert b"CLKRDY TIMEOUT" not in m.group(0)
    print(f"    console: {m.group(0).decode().strip()}")


def test_baud_rate_and_chipid_source(project):
    """The emulator does not time UART bits, so the baud rate is proven from
    what the firmware programs: baud = clk / (16 * divisor) (uart_regs.v:690-707)."""
    with boot(project, trace=True) as emu:
        emu.uart.expect(r"RS3100 bring-up CHIPID=0x31000A01\r\n", timeout=10)
    tr = trace_lines(emu)
    dll, dlm, lcr = writes(tr, "UART0", "DLL"), writes(tr, "UART0", "DLM"), writes(tr, "UART0", "LCR")
    assert dll and dlm and lcr, "divisor latch or LCR never written"
    divisor = (dlm[-1][1] << 8) | dll[-1][1]
    assert divisor, "divisor 0: the RTL sends nothing (uart_regs.v:704)"
    baud = CLK_HZ / (16 * divisor)
    assert abs(baud / 115200 - 1) < 0.02, f"divisor {divisor} gives {baud:.0f} baud"
    assert lcr[-1][1] == 0x03, f"LCR = 0x{lcr[-1][1]:02x}, expected 8N1 with DLAB off"
    first_tx = writes(tr, "UART0", "THR")[0][0]
    assert lcr[-1][0] < first_tx, "a byte was sent before the line was set up"
    # the banner value was read from the chip, not compiled in
    ids = reads(tr, "SYSCTRL", "CHIPID")
    assert ids and ids[0][1] == CHIP_ID and ids[0][0] < writes(tr, "UART0", "THR")[25][0]
    print(f"    divisor {divisor} -> {baud:.0f} baud ({(baud / 115200 - 1) * 100:+.2f} %), "
          f"LCR 0x{lcr[-1][1]:02x}, CHIPID read 0x{ids[0][1]:08X}")
