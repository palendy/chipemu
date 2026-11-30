---
name: emu-nx2200
description: "Launch, check, drive and observe the NX2200 (Cortex-M33) emulator with the bring-up firmware in firmware/bringup on the virtual NX2200-EVK board. Use when building, running, testing or debugging NX2200 firmware on chipemu, or when chip.yaml or ip/nx_*.yaml changed."
---

# NX2200 on chipemu

All paths are relative to the repository root. The chip is `chip.yaml` + `ip/nx_*.yaml`, written from `docs/NX2200-datasheet.md` rev 0.7. The firmware project is `firmware/bringup` (GCC, `arm-none-eabi-gcc -mcpu=cortex-m33`). Run every `chipemu` project command from `firmware/bringup` (it finds `chipemu.yaml` there) or pass `-p firmware/bringup/chipemu.yaml`.

Never edit `build/`, `firmware/bringup/build/chipemu/` (`chip.emu.json`, `nx2200_regs.h`, `model-report.md`, `renode/`). Change the YAML; `chipemu build` regenerates them.

## Doctor

```
chipemu doctor                 # last line must be OK
chipemu validate chip.yaml     # must end "OK: nx2200 - 5 peripherals, 0 errors, 3 warnings, 22 assumptions"
```

The 3 warnings are deliberate unbound roles (`tx_ready`, `periodic`, `prescale`); see Gotchas.

## Launch

```
cd firmware/bringup
chipemu build                  # regenerates the header, then make -> build/fw.elf
chipemu flash                  # "downloaded fw.elf -> FLASH @0x00000000"
chipemu run --timeout 2        # console on the terminal; omit --timeout to stay attached
chipemu run --trace --timeout 2   # every register access on stderr
chipemu debug                  # halted at reset, GDB server on :1234
```

Ready means this on the console:

```
NX2200 bring-up
CHIPID=0x22000001
TICK started
TEMP WHO_AM_I=0xA1 OK
tick=1 LED1=1
```

`tick=N` lines stop after `tick=10`; the LED keeps blinking.

## Test

```
cd firmware/bringup
chipemu test -v                          # 6 tests, expect "6 passed"
chipemu test tests/test_2_tick.py -v     # one step
```

Tests are numbered in bring-up order: `test_1_console`, `test_2_tick`, `test_3_twi`, `test_4_trace`. If an early one fails, fix it before reading later failures.

## Drive

The firmware has no shell. Drive it through the board in `firmware/bringup/devices.py`:

```python
from chipemu.host import Emulator

def test_example(project):
    devs = project.devices()             # {"TWI0": [EvkTempSensor], "PORT0": GPIOPort}
    sensor, port = devs["TWI0"][0], devs["PORT0"]
    sensor.regs[0x0F] = 0x5C             # change WHO_AM_I before boot
    sensor.set_temperature(31.5)         # regs 0x00/0x01, MSB first, 1/256 degC
    sensor.nack_writes = True            # fault: NACK every data byte
    port.set_input(2, 1)                 # user button (pin 2) pressed
    with Emulator(project.chip, firmware=project.p("firmware"), devices=devs,
                  build_dir=project.build_dir, trace=False) as emu:
        emu.uart.expect(r"CHIPID=0x22000001", timeout=10)
        emu.uart.write("x")              # bytes to UART0 RX (firmware does not read them yet)
        port.wait_for(lambda p: p.toggles(5) >= 2, timeout=5)   # LED1 = pin 5
    print(sensor.log, port.history)      # bus operations, (time, DOUT) pairs
```

Leave `"TWI0"` out of the devices dict to get an empty bus (address NACK).

## Evidence

- `chipemu test -v` output: paste it whole. Each test prints the console line or device state it checked.
- `firmware/bringup/evidence/trace.log`: full register trace, rewritten by `test_4_trace`. Grep it for `unmodelled`; there must be no hit.
- Device state: `sensor.log` (bus sequence) and `port.history` / `port.toggles(5)`.
- Spec decisions: `decisions.tsv`. Open assumptions: `build/model-report.md` after `chipemu gen chip.yaml -o build`.

## Cleanup

The emulator is a child of the test or of `chipemu run` and stops with it. Do not kill QEMU processes globally. `build/` and `firmware/bringup/build/` may be deleted. Keep `firmware/bringup/evidence/` and `decisions.tsv`.

## Gotchas

Open assumptions that change what firmware sees (full list in `model-report.md`):

- **UART0 interrupt number.** The spec uses IRQn 10 (datasheet §3 table). Datasheet §5 says "interrupt line 9". Unconfirmed. Do not write a UART RX interrupt handler against either number without the design team's answer.
- **TICK ONESHOT is not modelled.** The emulated timer always reloads. Firmware that sets `CTRL.ONESHOT` sees repeated TF events here and one on silicon.
- **TICK period.** Emulator: first TF after LOAD counts, then LOAD+1 counts apart. The datasheet does not say LOAD or LOAD+1.
- **PCLKDIV has no effect.** TICK always counts at 32 MHz (reset PCLK). Changing `SYSCON.PCLKDIV` changes the rate on silicon, not here.
- **Never busy.** `UART0.STAT.TXBUSY` and `TWI0.STAT.BUSY` always read 0, and `TWI0.STAT.DONE` is set at once. Polling loops with wrong polarity or missing waits pass here and fail on silicon.
- **UART0 CTRL.EN and BAUD are not enforced.** Output appears even with EN=0 or a wrong divider. `test_4_trace` checks the BAUD value written instead.
- **PORT0 DIR does not gate outputs.** The board sees DOUT even when the pin is an input. `test_4_trace` checks the DIR write instead.
- **Sensor.** The datasheet gives only address 0x48, WHO_AM_I and the temperature registers. Everything else in `EvkTempSensor` is assumed.

Feature map: `features/README.md`.
