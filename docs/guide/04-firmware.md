# 4. 펌웨어 빌드, 다운로드, 실행, 디버그

펌웨어 폴더에 `chipemu.yaml`을 둡니다([예시](../../examples/firmware/demo_m4/chipemu.yaml)).

```bash
chipemu build                       # 헤더 재생성 + make (TOOLCHAIN=gcc|armclang|armcc)
chipemu flash                       # ELF/HEX/BIN을 가상 플래시에 다운로드
chipemu run                         # 리셋부터 부팅, UART가 터미널에 연결
chipemu run --trace                 # 모든 레지스터 접근 로그, (unmodelled) 접근 표시
chipemu debug                       # 리셋에서 정지, GDB :1234
chipemu test                        # tests/test_*.py
```

armcc/armclang은 `--toolchain armclang --toolchain-path <bin>` 또는 `chipemu.yaml`의 `toolchain:`으로
바꿉니다. 예시 Makefile의 armlink scatter 파일은 아직 실제 라이선스 환경에서 검증하지 못했습니다.

펌웨어가 멈추거나 이상하면 `triage` 스킬이 먼저 "에뮬레이터 문제냐 펌웨어 문제냐"를 설계 원문
기준으로 판정합니다. 판정 전에는 어느 쪽도 고치지 않습니다.

## Renode로 실행

같은 칩, 같은 펌웨어, 같은 테스트를 Renode에서도 돌립니다. QEMU 빌드 없이 시작할 수 있고, Windows용
Renode 설치본도 있습니다.

```bash
chipemu doctor                      # renode 실행 파일 위치 확인 (~/.chipemu/config.json "renode")
chipemu run  --backend renode
chipemu test --backend renode       # 또는 CHIPEMU_BACKEND=renode
```

Renode는 시작할 때 `runtime/renode/ChipEmuPeriph.cs`를 컴파일하므로 약 5초가 더 걸립니다.

## armclang / armcc

`chipemu.yaml`에 `toolchain: armclang`(또는 `armcc`), `toolchain_path: <bin>`을 적거나 명령에
`--toolchain armclang --toolchain-path <bin>`을 줍니다. Arm 라이선스(Arm UBL, 또는 비상업용 Keil MDK
Community)가 필요합니다. 클라우드에서 쓰려면 환경 설정에서 `artifacts.tools.arm.com` 접근을 허용하고
라이선스 서버를 지정해야 합니다.
