# 3. 설계 문서와 RTL로 칩 만들기

칩은 `chip.yaml` 하나와 재사용 IP 파일(`ip/*.yaml`)로 표현합니다. 형식은
[spec-format](../../skills/emu-mode/references/spec-format.md)에 있습니다.

입력별 경로:

- 설계 문서, 데이터시트: `spec-from-docs` 스킬. 표에서 값을 읽고, 모든 값에 출처(문서, 절, 표)를 붙입니다.
- IP-XACT: `eac import-ipxact comp.xml -o ip/<블록>.yaml` 후 `model-ip`로 동작 모델과 역할을 붙입니다.
- RTL: `eac rtl-scan rtl/*.sv`로 후보를 뽑고, `spec-from-rtl`로 쓰기 디코드, 읽기 mux, W1C, 리셋값을 읽습니다. 펌웨어 테스트가 통과하면 `eac cosim`으로 모델을 RTL과 대조합니다([7장](./07-check-against-rtl.md)).

검증 순서:

```bash
eac validate chip.yaml     # 주소 겹침, IRQ 범위, 필수 역할
eac gen chip.yaml          # build/ 에 에뮬레이터 사양, C 헤더, model-report.md
```

`model-report.md`의 "Assumptions" 목록이 설계팀에 확인할 항목입니다. 이후 `spec-auditor` 에이전트가
모든 값을 원문과 대조하고, 해석이 갈리면 `interrogate-spec`이 여러 모델로 반박해 증거가 있는 것만 남깁니다.

문서가 개정되면 `eac diff old.yaml chip.yaml`이 모델에서 바뀐 것을 정확히 보여 줍니다.

## 벤더가 SVD를 주는 칩

CMSIS-SVD가 있으면 레지스터는 그대로 가져오고, chip.yaml에는 동작만 적습니다
([STM32F407 예시](../../examples/chips/stm32f407/chip.yaml)).

```yaml
svd: vendor/STM32F407.svd          # 주변장치, 레지스터, 필드, 리셋값
peripherals:
  - name: USART2                   # SVD의 같은 이름 항목 위에 덮임
    model: uart
    irq: 38
    roles: {tx_data: DR.DR, rx_data: DR.DR, tx_ready: SR.TXE, rx_valid: SR.RXNE}
    overrides: {SR: {reset: 0xC0}} # SVD가 틀린 곳, assumed:에 근거를 적음
```

역할로 안 되는 블록(이벤트 기반 I2C, 에지 검출 인터럽트)은 `model: host`로 두고 Python 모델을 씁니다.
SVD는 종종 틀립니다. 벤더 예제 펌웨어를 무수정으로 돌려 멈추는 곳이 SVD 오류의 가장 빠른 탐지기입니다.
