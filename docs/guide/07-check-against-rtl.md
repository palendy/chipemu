# 7. 에뮬레이터를 RTL과 대조하기 (`eac cosim`)

에뮬레이터는 모델이 맞는 만큼만 믿을 수 있습니다. RTL이 있으면 같은 펌웨어 실행을 RTL 시뮬레이션에
그대로 재생해, 에뮬레이터가 RTL과 같은 값과 같은 핀 신호를 내는지 확인합니다.

```bash
eac test --record        # 테스트마다 레지스터 접근, 인터럽트, GPIO, 버스 트랜잭션 기록 (QEMU)
eac cosim                # 기록을 RTL에 재생 (cocotb + Icarus, --sim verilator 가능)
```

재생할 때 하는 일:

- **레지스터 쓰기**는 RTL 버스(Wishbone 또는 APB)에 그대로 씁니다.
- **레지스터 읽기**는 RTL에서 읽어 에뮬레이터 값과 비교합니다.
  - RTL은 실제 클럭이 걸리므로 값이 나올 때까지 기다립니다. 끝내 안 나오면 불일치입니다.
  - 펌웨어의 폴링 루프는 값이 바뀌는 읽기만 남깁니다.
- **인터럽트 선과 GPIO 출력**은 에뮬레이터와 같은 레벨이 되어야 합니다.
- **I2C, SPI, UART 핀**에는 비트 단위 장치 모델이 붙어 동작합니다.
  - 응답은 보드 장치가 실제로 돌려준 값을 그대로 씁니다(ACK/NACK, 데이터).
  - 각 모델은 RTL이 핀에 낸 주소와 바이트가 에뮬레이터 때와 같은지 확인합니다.

결과는 테스트마다 MATCH 또는 DIFF로 나오고, `build/eac/cosim/<test>.md`에 세 가지가 정리됩니다.

- 불일치 목록.
- RTL에서 시간이 걸린 레지스터. 실리콘에서 실제로 기다리게 되는 폴링입니다.
- 인터럽트 주기 비교.

## 설정

chip.yaml의 `rtl:` 절에 RTL을 어떻게 구동할지 적습니다. 형식은
[spec-format의 RTL section](../../skills/emu-mode/references/spec-format.md)에 있습니다.

- 파일 목록.
- top 모듈(CPU가 구동하는 버스 포트를 가진 모듈).
- 클럭과 리셋.
- 버스와 베이스 주소.
- 주변장치별 IRQ 선.
- UART, I2C, SPI, GPIO 핀.

## 불일치가 나오면

각 행은 셋 중 하나입니다. 어느 쪽인지 RTL을 기준으로 먼저 판단합니다.

| 원인 | 고칠 곳 |
|---|---|
| 에뮬레이터에 RTL의 비트나 동작이 없음 | 모델(역할, 옵션, mirrors, clears) |
| 펌웨어가 RTL이 하지 않는 동작에 기대고 있음 | 펌웨어. 그리고 옛 펌웨어가 에뮬레이터에서도 실패하도록 모델을 RTL처럼 맞춤 |
| RTL이 설계 문서와 다름 | RTL 담당자에게 근거와 함께 전달 |

## 예: RS3100

[`examples/rtl/rs3100`](../../examples/rtl/rs3100/)은 RTL과 보드 문서만 있는 Cortex-M3 칩입니다.
구성은 OpenCores uart16550, i2c, simple_spi, gpio와 자체 sysctrl, 타이머, 인터커넥트입니다.

첫 대조에서 데이터시트 없이는 알기 어려운 차이 두 가지가 나왔습니다.

1. **I2C SR.BUSY:** RTL은 START부터 STOP까지 BUSY를 1로 보여 주는데, 에뮬레이터에는 이 비트가 없었습니다.
   새 역할 `bus_busy`로 모델에 넣었습니다.
2. **STOP 뒤 RXACK:** 이 i2c 코어는 버스에 STOP이 나오면 RXACK를 0으로 지웁니다.
   - 그래서 STA|WR|STO를 한 번에 보내고 RXACK를 읽는 펌웨어는 실리콘에서 응답 없는 장치도 ACK로 봅니다.
   - 에뮬레이터는 NACK을 보여 줘서 이 버그를 숨기고 있었습니다.
   - 옵션 `stop_clears_nack`로 에뮬레이터를 RTL처럼 바꿨고, 이제 옛 펌웨어는 에뮬레이터에서도 "0x51 ACK"를 찍습니다.
   - 펌웨어는 STOP 전에 RXACK를 읽도록 고쳤습니다.

고친 뒤의 결과는 다음과 같습니다.

```
MATCH test_dev__test_all: 208 reads (114 at once, 94 after waiting, 0 not compared, 0 mismatched;
  33976 polling re-reads folded), 200 writes, irq 124/124, i2c 19/19, spi 4/4, uart_tx 1/1,
  uart_rx 3/3, gpio 9/9
```
