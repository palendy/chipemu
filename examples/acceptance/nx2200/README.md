# Acceptance run: NX2200 from a datasheet, through `/chipemu:emu-mode`

A fresh Claude Code session with only this plugin installed got `docs/NX2200-datasheet.md`
(a fictional Cortex-M33 MCU) and one prompt: build the chip description, a GCC bring-up
firmware and tests proving the UART boot banner with CHIPID, the TICK interrupt blinking LED1,
and the sensor's WHO_AM_I over TWI0. Nobody answered questions. It took 125 turns and wrote
everything here except `tests/test_5_oneshot.py`.

The datasheet hides four traps. The run handled all four:

| Trap | What the run did |
|---|---|
| UART0 interrupt is 10 in the §3 table and 9 in the §5 text | used 10, cited both, listed it for the design team |
| STAT.TXBUSY is the opposite of `tx_ready` | did not bind it plainly |
| CTRL.ONESHOT is the opposite of `periodic` | did not bind it plainly, flagged a runtime gap |
| TICK runs on PCLK = HCLK/(PCLKDIV+1) = 32 MHz, not 64 MHz | clock_hz 32 MHz with the derivation |

The runtime gap it flagged was real. chipemu v0.3 added inverted bindings (`!REG.FIELD`) and
fixed a one-shot timer restarting on the next register write; both bindings now use `!`, and
`test_5_oneshot.py` proves one TF event with ONESHOT=1 (and fails without the binding).

```bash
cd firmware/bringup
chipemu build && chipemu test                  # 7 passed
chipemu test --backend renode                  # 7 passed
```

`decisions.tsv` is the run's decision log, `.claude/skills/emu-nx2200/` the chip skill it generated.
