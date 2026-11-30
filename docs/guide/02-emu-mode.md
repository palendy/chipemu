# 2. `/emu-mode`로 일 시키기

모드는 요청을 10개 플레이북 중 하나에 맞추고, 그 단계를 todo 목록에 그대로 복사한 뒤 진행합니다.

| 하고 싶은 일 | 플레이북 |
|---|---|
| 설계 문서/RTL로 새 칩 에뮬레이터 | New chip |
| IP 블록 하나 추가 | Add an IP block |
| 설계 문서 새 리비전 반영 | Spec revision |
| 기존 펌웨어를 수정 없이 올리기 | Firmware bring-up |
| 펌웨어 버그 재현과 수정 | Firmware bug |
| 센서, PMIC, 플래시 같은 보드 부품 모델 | Board device |
| 회귀 테스트 묶음 | Regression suite |
| 읽기만 하는 질문 | Investigation |
| 실리콘/FPGA 나온 뒤 차이 정리 | Silicon correlation |
| 기존 동작 모델로 안 되는 IP(DMA, WDT 등) | Extend the runtime |

좋은 프롬프트에는 네 가지가 들어갑니다. 목표, 통과/실패로 판정되는 완료 조건, 입력 파일 경로,
진짜 제약입니다.

```text
/chipemu:emu-mode docs/DM4100_spec_r0.3.pdf 로 에뮬레이터를 만들어줘. 예시 펌웨어가 타이머 인터럽트까지
돌면 완료. 문서에 없는 값은 가정으로 표시만 하고 묻지 마.
```

```text
/chipemu:emu-mode fw/sensor_hub 펌웨어를 수정 없이 올려줘. "SENSOR HUB READY" 배너가 나오면 완료.
```

모드는 문서에 없는 사실을 질문으로 멈추지 않고 `assumed:`로 표시한 뒤 계속합니다. 마지막 답변에
가정 목록이 모이니, 그걸 설계팀에 확인하면 됩니다.
