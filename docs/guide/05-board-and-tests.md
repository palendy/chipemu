# 5. 보드 장치와 회귀 테스트

칩 밖의 부품은 PC 쪽 Python 객체입니다. 펌웨어가 I2C/SPI/eMMC/GPIO 컨트롤러를 조작하면 트랜잭션이
이 객체로 전달됩니다([예시](../../examples/firmware/demo_m4/devices.py)).

```python
def make_devices():
    return {
        "I2C0": [I2CEeprom(addr=0x50, init=b"BOARD-ID")],
        "SPI0": SPINorFlash(jedec_id=b"\xEF\x40\x18"),
        "MMC0": EMMC("build/emmc.img", size=64 << 20),
        "GPIO0": GPIOPort(inputs=0x0001),
    }
```

새 부품은 `board-device` 스킬이 데이터시트 기준으로 `I2CDevice`/`SPIDevice`를 상속해 만듭니다.
NACK, CRC 오류, busy 유지 같은 오류 주입도 여기서 합니다.

테스트는 에뮬레이터 내부가 아니라 사용자가 관찰하는 것(콘솔, 장치 메모리, GPIO 이력)을 검사합니다.

```python
with Emulator(project.chip, firmware=fw, devices=devs) as emu:
    emu.uart.expect("ALL TESTS PASSED")
    assert devs["GPIO0"].toggles(3) >= 6
```

CI에서는 QEMU를 한 번 빌드해 캐시하고, 커밋마다 `chipemu build && chipemu test`만 돌립니다.
