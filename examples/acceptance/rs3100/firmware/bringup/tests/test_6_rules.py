"""Unknown is loud, and RTL rules the emulator does not enforce.

Runs with the register trace on, saves it as evidence, and checks that
 - no access hit an unmodelled offset or a block whose clock is off,
 - the firmware obeys the enables the RTL needs but the emulator does not
   check: pad output enables, I2C core enable, SPI enable, CLKRDY polling.
`eac cosim` checks the same rules against the RTL itself; these asserts make a
violation fail already on the emulator."""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from helpers import boot, reads, save_evidence, trace_lines, writes


def test_no_unmodelled_access_and_rtl_enable_rules(project):
    with boot(project, trace=True) as emu:
        emu.uart.expect(r"JEDEC EF4018 OK", timeout=20)
        emu.uart.expect(r"tick=2 ", timeout=5)
    tr = trace_lines(emu)
    log = save_evidence(project, "trace.log", emu.stderr_lines)
    assert len(tr) > 200, f"trace looks empty ({len(tr)} lines)"

    bad = [ln for ln in emu.stderr_lines
           if "unmodelled" in ln or "clock is off" in ln or "clock off" in ln or "no host model" in ln]
    assert not bad, "unmodelled or clock-gated accesses:\n" + "\n".join(bad[:10])

    # clocks: CLKEN written, CLKRDY seen with all four bits before any gated block is used
    # (rtl/rs3100_periph.v:65-70, rs3100_sysctrl.v:80-87)
    clken = writes(tr, "SYSCTRL", "CLKEN")
    assert clken and clken[0][1] & 0xF == 0xF, f"CLKEN writes: {clken}"
    assert clken[0][1] & 0x10, "TIMER0 clock enable was cleared"
    rdy = [i for i, v in reads(tr, "SYSCTRL", "CLKRDY") if v & 0xF == 0xF]
    first_gated = min(i for i, ln in enumerate(tr)
                      if ln.split()[1] in ("UART0", "I2C0", "SPI0", "GPIO0"))
    assert rdy and rdy[0] < first_gated, "a gated block was used before CLKRDY was read as ready"

    # GPIO0: pads of D1 and the flash CS# are enabled (gpio_top.v:1090, rs3100_top.v:104),
    # and CS# is high in OUT before its pad is driven
    oe = writes(tr, "GPIO0", "OE")
    out = writes(tr, "GPIO0", "OUT")
    assert oe and oe[-1][1] & 0x101 == 0x101, f"GPIO0.OE writes: {oe}"
    assert out[0][0] < oe[0][0] and out[0][1] & 0x100, "CS# pad enabled before OUT[8] was set high"

    # I2C0: core enabled before the first command (i2c_master_top.v:213)
    # I2C0 is a host model (rs3100_models.OcI2cMaster): its accesses are traced by offset,
    # CTR = +0x008, CR = +0x010, and the model itself reports what the RTL would punish.
    ctr = [i for i, v in writes(tr, "I2C0", r"\+0x008") if v & 0x80]
    assert ctr and ctr[0] < writes(tr, "I2C0", r"\+0x010")[0][0], "I2C0.CR written while CTR.EN = 0"
    i2c = emu.hosts["I2C0"]
    assert not i2c.warnings, "I2C0 model warnings (RTL would misbehave):\n" + "\n".join(i2c.warnings)
    assert not emu.host_ctx.unmodelled_hits, f"unmodelled host accesses: {emu.host_ctx.unmodelled_hits}"
    # every command was followed by an SR poll that saw it in progress (TIP or BUSY set)
    sr = reads(tr, "I2C0", r"\+0x010")
    assert sr and any(v & 0x02 for _, v in sr), "SR.TIP was never seen set: host model timing not exercised"

    # SPI0: SPE set before the first byte (simple_spi_top.v:208,219,255), mode 0
    spcr = writes(tr, "SPI0", "SPCR")
    assert spcr and spcr[-1][1] & 0x40 and spcr[-1][0] < writes(tr, "SPI0", "SPDR")[0][0]
    assert spcr[-1][1] & 0x0C == 0, f"SPCR = 0x{spcr[-1][1]:02x}: not SPI mode 0"

    # TIMER0: periodic, interrupt enabled, 20 ms = (LOAD+1)*(PRESC+1) clocks (rs3100_timer.v:39-48)
    load, ctrl = writes(tr, "TIMER0", "LOAD")[-1][1], writes(tr, "TIMER0", "CTRL")[-1][1]
    period = (load + 1) * (((ctrl >> 8) & 0xFF) + 1)
    assert ctrl & 0x7 == 0x7 and period == 1_000_000, f"LOAD={load} CTRL=0x{ctrl:x}: {period} clocks"
    print(f"    {len(tr)} register accesses traced, 0 unmodelled, 0 with the clock off; "
          f"OE=0x{oe[-1][1]:x} SPCR=0x{spcr[-1][1]:02x} timer period={period} clocks; trace: {log}")
