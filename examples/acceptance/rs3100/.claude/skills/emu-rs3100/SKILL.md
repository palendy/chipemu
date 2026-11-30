---
name: emu-rs3100
description: "Launch, check, drive and observe the RS3100 (Cortex-M3) emulator with the bring-up firmware in firmware/bringup on the virtual RS3100-EVK board, and cross-check it against the RTL in rtl/. Use when building, running, testing or debugging RS3100 firmware on EAC, or when chip.yaml, ip/*.yaml or the RTL changed."
---

# RS3100 on EAC

All paths are relative to the repository root. The chip is `chip.yaml` + `ip/*.yaml`, written from the RTL in `rtl/` (there is no datasheet; every value cites RTL `file:line`). The board is `board/EVK.md` rev B. The firmware project is `firmware/bringup` (GCC, `arm-none-eabi-gcc -mcpu=cortex-m3`). Pass `-p firmware/bringup/eac.yaml` to every project command, or run it from `firmware/bringup`.

Never edit `firmware/bringup/build/eac/` (`chip.emu.json`, `rs3100_regs.h`, `model-report.md`, `renode/`). Change the YAML; `eac build` regenerates them. Never edit `rtl/`.

## Doctor

```
eac doctor                 # last line must be OK; the cosim line must list cocotb and a simulator
eac validate chip.yaml     # must end "OK: rs3100 - 6 peripherals, 0 errors, 3 warnings, 44 assumptions"
```

The 3 warnings are roles the RTL has no register for (`cs`, `set`, `clr`); each has an `assumptions` line.

I2C0 is `model: host`: its behaviour is the Python class `OcI2cMaster` in `models/rs3100_models.py`, which eac loads from the chip's `models/` folder. Its trace lines show offsets, not names (`[eac] I2C0 W +0x010 <- 0x00000090 (host)`), and it prints `[eac] I2C0 !! ...` when firmware does something the RTL would punish.

## Launch

```
eac build -p firmware/bringup/eac.yaml                 # regenerates the header, then make -> build/fw.elf
eac run -p firmware/bringup/eac.yaml --timeout 3       # console on the terminal; omit --timeout to stay attached
eac run -p firmware/bringup/eac.yaml --trace --timeout 3   # every register access on stderr
eac debug -p firmware/bringup/eac.yaml                 # halted at reset, GDB server
```

Ready means this on the console:

```
RS3100 bring-up CHIPID=0x31000A01
EEPROM A55AC33C OK
I2C 0x51 NACK
JEDEC EF4018 OK
TIMER0 20ms
tick=1 D1=1
```

`tick=N` lines stop after `tick=8`; LED D1 keeps toggling every 20 ms.

## Test

```
eac test -p firmware/bringup/eac.yaml -v                    # 11 tests, expect "11 passed"
eac test -p firmware/bringup/eac.yaml --backend renode      # same tests on Renode
eac test -p firmware/bringup/eac.yaml -k test_4_nack -v     # one step
```

Tests are numbered in bring-up order: `test_1_console`, `test_2_timer`, `test_3_eeprom`, `test_4_nack`, `test_5_flash`, `test_6_rules`. If an early one fails, fix it before reading later failures.

## RTL cross-check

```
eac test -p firmware/bringup/eac.yaml --record       # QEMU only; writes build/eac/cosim/traces/*.jsonl
eac cosim -p firmware/bringup/eac.yaml               # Icarus; add --sim verilator, -k NAME
```

Each recording is replayed into `rs3100_periph` (the Wishbone port behind the AHB bridge; the CPU is a black box). One line per test, MATCH or DIFF, and a report `firmware/bringup/build/eac/cosim/<test>.md`. The whole suite takes 10 to 30 minutes on Icarus; the blink test alone is about 8 M clock cycles. Expected: `MATCH` on all 11 lines with `0 mismatched`.

```
python3 firmware/bringup/tools/mutation_check.py     # 8 broken firmware copies; expect 8 lines starting CAUGHT
```

## Drive

The firmware has no shell. Drive it through the board in `firmware/bringup/devices.py`:

```python
from eac.host import Emulator

def test_example(project):
    devs = project.devices()        # {"I2C0": EvkI2CBus, "SPI0": W25Q128JV, "GPIO0": EvkGpio}
    ee, flash, port = devs["I2C0"][0x50], devs["SPI0"], devs["GPIO0"]
    ee.mem[0x100:0x104] = b"\x00" * 4      # EEPROM contents before boot
    ee.write_cycle_s = 0                   # fault hooks: write_cycle_s, nack_data, corrupt_mask
    flash.jedec = bytes([0xC2, 0x20, 0x18])
    del devs["I2C0"][0x50]                 # remove a part: its address then NACKs
    with Emulator(project.chip, firmware=project.p("firmware"), devices=devs,
                  build_dir=project.build_dir, trace=False) as emu:
        emu.uart.expect(r"JEDEC (\S+)", timeout=20)
        port.wait_for(lambda p: p.toggles(0) >= 2, timeout=5)    # LED D1 = pin 0
        port.press(4, active_high=False)   # SW2 (the firmware does not read it yet)
    print(ee.log, devs["I2C0"].addressed, flash.log, port.history)
```

`tests/helpers.py` has `boot()`, and `writes()` / `reads()` to pull register accesses out of a `trace=True` run.

## Evidence

- `eac test -v` output: paste it whole. Each test prints the console line and the device state it checked.
- `firmware/bringup/evidence/trace.log`: full register trace, rewritten by `test_6_rules`. Grep it for `unmodelled` and `clock is off`; there must be no hit.
- `firmware/bringup/evidence/eac-test-qemu.log`, `eac-test-renode.log`, `eac-cosim.log`, `mutation-check.log`: the last full runs.
- `firmware/bringup/build/eac/cosim/<test>.md`: mismatches, RTL wait times, interrupt periods.
- Spec decisions: `decisions.tsv`. Open assumptions: `firmware/bringup/build/eac/model-report.md`.

## Cleanup

The emulator and the RTL simulator are children of the test or command and stop with it. Do not kill QEMU, Renode or vvp processes globally. `firmware/bringup/build/` may be deleted. Keep `firmware/bringup/evidence/` and `decisions.tsv`.

## Gotchas

Open items that change what firmware sees (full list in `model-report.md`):

- **No known cosim DIFF.** Any DIFF row is new. Decide first which side is wrong, with the RTL as the judge.
- **I2C0 RXACK:** reads 0 after STOP and during a START; after a read command it is the acknowledge bit the master sent. Modelled in `OcI2cMaster` as in the RTL. Read RXACK after the byte, before STO.
- **I2C0 timing:** a command's result appears after one SR read with TIP (or BUSY after STO) set. On the RTL a byte takes about 4600 clocks at PRER = 99.
- **Enables the emulator does not enforce:** `SPI0.SPCR.SPE`, `GPIO0.OE`, the UART divisor (`I2C0.CTR.EN` is enforced by the host model). `test_6_rules` and `test_1_console` check the register writes; cosim checks the pins.
- **Waits the emulator does not need:** `CLKRDY` (16 clocks), `LSR.THRE`, `SPSR.RFEMPTY` (`SR.TIP` and `SR.BUSY` polls are needed here too). Firmware without them passes here and fails on the RTL.
- **GPIO0 bus hazard on the RTL:** unaligned access or offset 0x40-0xFF hangs the CPU. The emulator does not.
- **SWRST** does not reset the emulated chip. **GPIO interrupts** never fire here.
- **Board parts** (`Eeprom24LC256`, `W25Q128JV`) are written from the datasheets as recalled; the datasheets are not in the repository.

Feature map: `features/README.md`.
