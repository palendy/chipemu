# Acceptance run: RS3100 from RTL only, through `/eac:emu-mode`

A fresh Claude Code session with only this plugin installed was given the RS3100 RTL
(`examples/rtl/rs3100/rtl`, with the OpenCores IP fetched) and its board guide
(`examples/rtl/rs3100/board/EVK.md`). There was no datasheet. The prompt asked for a chip
description, a GCC bring-up firmware, and tests with board devices proving these behaviours:

- the UART0 banner with CHIPID at 115200;
- the TIMER0 interrupt blinking LED D1;
- an I2C EEPROM write and read-back;
- a NACK at I2C address 0x51;
- the SPI NOR JEDEC ID.

It also said "the emulator must behave like the RTL". Nobody answered questions. The run
took 206 turns and about 19 USD, and wrote everything here.

| | Result |
|---|---|
| Chip | `chip.yaml` + 6 IP files. Every value cites RTL `file:line`; 44 `assumed:` items grouped for design, RTL, IP vendor and board teams |
| Firmware | `firmware/bringup` (GCC, Cortex-M3) |
| Tests | 11, each required behaviour with a negative twin (missing EEPROM, corrupting EEPROM, fitted 0x51, other JEDEC ID) |
| QEMU / Renode | 11/11 / 11/11 |
| `eac cosim` against the RTL (Icarus) | 11/11 MATCH |
| Mutation check | `tools/mutation_check.py`: 8 firmware mistakes the RTL punishes, all caught on the emulator |
| Spec audit | `spec-auditor` checked about 350 values: no wrong register value, 8 notes fixed |

## What the RTL taught it

These are the traps a datasheet-less chip hides. The run found each one in the RTL and
proved it on the emulator.

| Trap | Where | What the run did |
|---|---|---|
| Only TIMER0 is clocked after reset; the interconnect drops accesses to an unclocked block | `rs3100_sysctrl.v`, `rs3100_periph.v:65-70` | `clock_gate` on every block; the firmware sets CLKEN and polls CLKRDY |
| 16550 registers at a 4-byte stride | `rs3100_periph.v:108` | `ns16550` with `reg_shift: 2` |
| I2C RXACK is cleared by any STOP | `i2c_master_bit_ctrl.v:720` | the firmware reads RXACK before STO (a mutation that reads it after is caught) |
| I2C RXACK after a read shows the master's own ACK bit | `i2c_master_byte_ctrl.v:484` | found by `eac cosim` (8 of 11 tests DIFF), fixed in the model, then MATCH |
| I2C CR is ignored while CTR.EN = 0 | `i2c_master_top.v:213` | modelled; a mutation without EN is caught |
| SPI NOR chip select is a GPIO line | `board/EVK.md` | `devices.py` drives the flash's CS from GPIO0[8] |
| GPIO0 hangs the bus on unaligned or high offsets | `gpio_top.v:344-346` | reported to the RTL owner (the emulator does not hang) |

## The runtime gap it found, and what EAC changed

The built-in `i2c` model had no way to say "RXACK after a read is the ACK bit the master
sent". The run did what `model-ip` says when roles cannot express a behaviour. It wrote a
Python host model from the RTL (`firmware/bringup/rs3100_models.py`) and reached MATCH with it.

EAC v0.4 then added that behaviour to both runtimes:

- the `send_nack` role and the `read_sets_nack` option;
- the `enable` role, which ignores commands while it is 0;
- `HostPeripheral.bus()`, so a host model's bus transactions are recorded for cosim (the run
  had to reach the bridge through a private attribute).

With the built-in model and these options
(`ip-library/opencores/i2c_master.yaml`), the same firmware is MATCH on the EEPROM and NACK
tests. Without `read_sets_nack` it is DIFF on exactly the row the run found:

```
| 402 | read | I2C0.SR | 0x41 | 0xc1 | bits 0x80 differ after 1500156 cycles |
```

The run's own host model is kept here unchanged.

## Rerun

```bash
python3 ../../rtl/rs3100/fetch_ip.py      # the OpenCores IP, once
cd firmware/bringup
eac build && eac test                      # 11 passed
eac test --backend renode                  # 11 passed
eac test --record && eac cosim             # 11 x MATCH, about 10 minutes on Icarus
```

`chip.yaml` cites RTL paths as `rtl/...`; in this repository they are under
`examples/rtl/rs3100/rtl/`, and `rtl.files` points there. `decisions.tsv` is the run's
decision log. `.claude/skills/emu-rs3100/` is the chip skill it generated. `firmware/bringup/evidence/`
holds its logs, which were written in its own working directory.
