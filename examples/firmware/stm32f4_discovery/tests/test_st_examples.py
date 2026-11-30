"""ST's own STM32F4-Discovery examples, built unmodified, on the emulated STM32F407.

Pass criteria are the ones in each example's readme.txt (LEDs), plus what the
PC-side peer board saw on the wire. The PC plays the second board.
"""
import os
import re
import sys
import time

from chipemu.host import Emulator

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import devices as board  # noqa: E402


def _run(project, example):
    devs = board.make_devices(example)
    elf = os.path.join(HERE, "build", example.split("/")[1] + ".elf")
    emu = Emulator(project.chip, firmware=elf, devices=devs,
                   build_dir=os.path.join(HERE, "build", "emu"))
    return emu, devs


def leds(port):
    o = port.out
    return {n: (o >> p) & 1 for n, p in (("LED4", board.LED4), ("LED3", board.LED3),
                                         ("LED5", board.LED5), ("LED6", board.LED6))}


def test_tim_timebase(project):
    """TIM3 update interrupt every 1 s (84 MHz / (PSC 8399+1) / (ARR 9999+1)) toggles LED4."""
    emu, devs = _run(project, "TIM/TIM_TimeBase")
    with emu:
        assert devs["GPIOD"].wait_for(lambda g: g.toggles(board.LED4) >= 4, timeout=8)
    t = [ts for ts, v in devs["GPIOD"].history]
    periods = [b - a for a, b in zip(t, t[1:])]
    assert all(0.95 < p < 1.05 for p in periods), f"LED4 period not 1 s: {periods}"


def test_gpio_exti(project):
    """Each falling edge on PA0 (user button) -> EXTI0 interrupt -> all four LEDs toggle."""
    emu, devs = _run(project, "GPIO/GPIO_EXTI")
    with emu:
        time.sleep(0.5)
        states = []
        for want in (0xF000, 0x0000, 0xF000):
            devs["GPIOA"].press(board.BUTTON, hold=0.1)
            devs["GPIOD"].wait_for(lambda g, w=want: g.out & 0xF000 == w, timeout=3)
            time.sleep(0.1)                       # no further toggles after one edge
            states.append(devs["GPIOD"].out & 0xF000)
    assert states == [0xF000, 0x0000, 0xF000], [hex(s) for s in states]


def _uart(project, example):
    emu, devs = _run(project, example)
    tx = board.example_tx_buffer(example)
    with emu:
        time.sleep(0.3)
        devs["GPIOA"].press(board.BUTTON)
        emu.uart.expect(re.escape(tx), timeout=5)          # board -> PC
        emu.uart.write(tx)                                 # PC (peer board) -> board
        devs["GPIOD"].wait_for(lambda g: g.out & (1 << board.LED4), timeout=5)
        st = leds(devs["GPIOD"])
    assert st["LED6"] and st["LED4"] and not st["LED5"], st


def test_uart_polling(project):
    _uart(project, "UART/UART_TwoBoards_ComPolling")


def test_uart_interrupt(project):
    _uart(project, "UART/UART_TwoBoards_ComIT")


def _bus(project, example, presses):
    emu, devs = _run(project, example)
    tx = board.example_tx_buffer(example)
    with emu:
        time.sleep(0.3)
        for _ in range(presses):
            devs["GPIOA"].press(board.BUTTON)
            time.sleep(0.3)
        devs["GPIOD"].wait_for(lambda g: g.out & (1 << board.LED6), timeout=5)
        st = leds(devs["GPIOD"])
    peer = devs["I2C1"][0] if "I2C1" in devs else devs["SPI2"]
    assert st["LED4"] and st["LED6"] and not st["LED5"], st
    assert bytes(peer.received) == tx, "peer board did not receive aTxBuffer"
    return peer


def test_i2c_polling_10bit(project):
    peer = _bus(project, "I2C/I2C_TwoBoards_ComPolling", presses=2)
    assert peer.sent == len(peer.reply), "master must read exactly the buffer, no extra byte"


def test_i2c_interrupt_10bit(project):
    peer = _bus(project, "I2C/I2C_TwoBoards_ComIT", presses=2)
    assert peer.sent == len(peer.reply)


def test_spi_polling(project):
    _bus(project, "SPI/SPI_FullDuplex_ComPolling", presses=1)


def test_spi_interrupt(project):
    _bus(project, "SPI/SPI_FullDuplex_ComIT", presses=1)
