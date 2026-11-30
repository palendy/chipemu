# 3. 설계 문서와 RTL로 칩 만들기

칩은 `chip.yaml` 하나와 재사용 IP 파일(`ip/*.yaml`)로 표현합니다. 형식은
[spec-format](../../skills/emu-mode/references/spec-format.md)에 있습니다.

입력별 경로:

- 설계 문서, 데이터시트: `spec-from-docs` 스킬. 표에서 값을 읽고, 모든 값에 출처(문서, 절, 표)를 붙입니다.
- IP-XACT: `chipemu import-ipxact comp.xml -o ip/<블록>.yaml` 후 `model-ip`로 동작 모델과 역할을 붙입니다.
- RTL: `chipemu rtl-scan rtl/*.sv`로 후보를 뽑고, `spec-from-rtl`로 쓰기 디코드, 읽기 mux, W1C, 리셋값을 읽습니다.

검증 순서:

```bash
chipemu validate chip.yaml     # 주소 겹침, IRQ 범위, 필수 역할
chipemu gen chip.yaml          # build/ 에 에뮬레이터 사양, C 헤더, model-report.md
```

`model-report.md`의 "Assumptions" 목록이 설계팀에 확인할 항목입니다. 이후 `spec-auditor` 에이전트가
모든 값을 원문과 대조하고, 해석이 갈리면 `interrogate-spec`이 여러 모델로 반박해 증거가 있는 것만 남깁니다.

문서가 개정되면 `chipemu diff old.yaml chip.yaml`이 모델에서 바뀐 것을 정확히 보여 줍니다.
