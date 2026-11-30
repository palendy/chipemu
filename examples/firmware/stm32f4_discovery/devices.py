"""Virtual STM32F4-Discovery board.

The ST examples are written for two boards wired together. Here the second
board is the PC: an I2C slave at the example's 10-bit address, an SPI slave,
and (in the tests) the UART peer. LEDs and the user button are GPIO ports.

  LED4 green PD12, LED3 orange PD13, LED5 red PD14, LED6 blue PD15
  User button PA0 (active high)     -- STM32F4-Discovery user manual UM1472
"""
import os
import re

from chipemu.host.devices import GPIOPort, I2CDevice, SPIDevice

LED4, LED3, LED5, LED6 = 12, 13, 14, 15
BUTTON = 0


def example_tx_buffer(example):
    """aTxBuffer[] as written in the example's main.c (what the peer board sends)."""
    here = os.path.dirname(os.path.abspath(__file__))
    src = open(f"{here}/vendor/examples/{example}/Src/main.c", encoding="latin-1").read()
    m = re.search(r'aTxBuffer\[\]\s*=\s*"([^"]*)"', src)
    return m.group(1).encode()


class I2CPeerBoard(I2CDevice):
    """The slave board of I2C_TwoBoards_*: receives a buffer, sends one back."""

    def __init__(self, addr, reply: bytes):
        super().__init__(addr)
        self.received = bytearray()
        self.reply = reply
        self.sent = 0

    def on_start(self, read):
        self.log.append(("start", "R" if read else "W"))

    def on_write(self, b):
        self.received.append(b)
        return True

    def on_read(self):
        b = self.reply[self.sent] if self.sent < len(self.reply) else 0xFF
        self.sent += 1
        return b


class SPIPeerBoard(SPIDevice):
    """The slave board of SPI_FullDuplex_*: shifts out its buffer while receiving."""

    def __init__(self, reply: bytes):
        super().__init__()
        self.reply = reply
        self.received = bytearray()

    def on_xfer(self, mosi):
        i = len(self.received)
        self.received.append(mosi)
        return self.reply[i] if i < len(self.reply) else 0xFF


def make_devices(example="TIM/TIM_TimeBase"):
    devs = {"GPIOA": GPIOPort(), "GPIOD": GPIOPort()}
    if example.startswith("I2C/"):
        devs["I2C1"] = [I2CPeerBoard(0x30F, example_tx_buffer(example))]
    if example.startswith("SPI/"):
        devs["SPI2"] = SPIPeerBoard(example_tx_buffer(example))
    return devs
