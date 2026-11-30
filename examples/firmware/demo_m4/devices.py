"""Virtual board for DM4100: the devices wired to the chip's pins.

`chipemu run` / `chipemu test` call make_devices(); the emulator forwards
every I2C/SPI/eMMC/GPIO transaction of the firmware to these objects.
"""
import os

from chipemu.host.devices import EMMC, GPIOPort, I2CEeprom, SPINorFlash


def make_devices():
    os.makedirs("build", exist_ok=True)
    emmc = EMMC("build/emmc.img", size=64 << 20)
    with open("build/emmc.img", "r+b") as f:          # boot sector content
        f.write(b"EMMC-BOOT-SECTOR")
    flash = SPINorFlash(jedec_id=b"\xEF\x40\x18")     # W25Q128-like
    flash.mem[:8] = b"SPIFLASH"
    return {
        "I2C0": [I2CEeprom(addr=0x50, size=256, init=b"BOARD-ID")],
        "SPI0": flash,
        "MMC0": emmc,
        "GPIO0": GPIOPort(inputs=0x0001),               # button on pin 0 pressed
    }
