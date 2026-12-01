# 7. 에뮬레이터를 RTL과 대조하기 (`eac cosim`)

에뮬레이터는 모델이 맞는 만큼만 믿을 수 있습니다. RTL이 있으면 같은 펌웨어 실행을 RTL 시뮬레이션에
그대로 재생해, 에뮬레이터가 RTL과 같은 값과 같은 핀 신호를 내는지 확인합니다.

```bash
eac test --record        # 테스트마다 레지스터 접근, 인터럽트, GPIO, 버스 트랜잭션 기록 (QEMU, Renode 둘 다: --backend renode)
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

### 소프트웨어 리셋

펌웨어가 `system_reset` 레지스터로 칩을 리셋하면 기록에 그 지점이 남고, 리포트 notes에 표시됩니다.
RTL도 그 지점에서 스스로 리셋되어야 대조가 맞습니다.

- 주변장치 서브시스템이 리셋을 입력으로만 받고 리셋 생성기가 CPU 쪽 top에 있으면, cosim 전용 wrapper가 필요합니다.
- wrapper에는 서브시스템과 리셋 생성기 사본을 넣고, CPU 쪽 요청은 0으로 묶습니다. 이를 `cosim/` 아래에 두고 `rtl.top`으로 지정합니다.
- 칩 RTL은 고치지 않습니다.
- wrapper 없이 돌리면, 리셋 뒤 읽기가 "after the system reset at event N: did the RTL reset?"라는 DIFF로 나옵니다.

## 예: RS3100

[`examples/rtl/rs3100`](../../examples/rtl/rs3100/)은 RTL과 보드 문서만 있는 Cortex-M3 칩입니다.
구성은 OpenCores uart16550, i2c, simple_spi, gpio와 자체 sysctrl, 타이머, 인터커넥트입니다.
[정문 모드 실증](../../examples/acceptance/rs3100/README.md)에서 새 세션이 이 RTL로 칩, 펌웨어,
테스트 11개를 만들었고, 11개 모두 MATCH입니다.

대조 과정에서 데이터시트 없이는 알기 어려운 i2c 코어의 동작 세 가지가 드러났고, 모두 모델에 들어갔습니다.

1. **SR.BUSY:** START부터 STOP까지 1입니다. `bus_busy` 역할로 넣었습니다.
2. **STOP 뒤 RXACK:** 버스에 STOP이 나오면 RXACK가 0이 됩니다.
   - STA|WR|STO를 한 번에 보내고 RXACK를 읽는 펌웨어는 실리콘에서 응답 없는 장치도 ACK로 봅니다.
   - `stop_clears_nack`를 켜면 그 펌웨어가 에뮬레이터에서도 "ACK"를 찍습니다.
   - 펌웨어는 STOP 전에 RXACK를 읽어야 합니다.
3. **읽기 뒤 RXACK:** 읽기 명령 뒤 RXACK는 마스터가 보낸 ACK 비트(CR.ACK)입니다.
   `read_sets_nack`과 `send_nack: CR.ACK`로 넣었습니다.

이 설정을 모은 것이 [ip-library/opencores/i2c_master.yaml](../../ip-library/opencores/i2c_master.yaml)입니다.

```
MATCH test_3_eeprom__test_write_4_bytes_and_read_back: 129 reads (31 at once, 98 after waiting,
  0 not compared, 0 mismatched; ...), 123 writes, i2c 34/34, uart_tx 1/1, gpio 1/1
```
