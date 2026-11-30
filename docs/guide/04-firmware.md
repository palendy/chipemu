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
