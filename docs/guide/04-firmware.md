# 4. 펌웨어 빌드, 다운로드, 실행, 디버그

펌웨어 폴더에 `eac.yaml`을 둡니다([예시](../../examples/firmware/demo_m4/eac.yaml)).

새 칩에 펌웨어가 아직 없으면 칩 정의에서 바로 만듭니다.

```bash
eac new-fw chip.yaml -o firmware/bringup     # Makefile, link.ld, <chip>.sct, startup, main.c, 첫 테스트
cd firmware/bringup && eac build && eac test # UART에 "hello from <chip>"이 나오면 통과
```

- 메모리 맵으로 GNU 링커 스크립트와 armlink scatter 파일을 같은 배치로 만듭니다.
- 벡터 테이블에는 칩의 모든 IRQ가 `<주변장치>_IRQHandler` (weak)로 들어갑니다.
- 콘솔 `putc`는 UART 모델과 역할, 클럭 게이트에서 만들어서 칩마다 맞습니다.
- Makefile은 eac 공용 규칙(`eac/data/toolchain.mk`)을 include 하므로 gcc, armclang, armcc가 같은 파일로 빌드됩니다.

```bash
eac build                       # 헤더 재생성 + make (TOOLCHAIN=gcc|armclang|armcc)
eac flash                       # ELF/HEX/BIN을 가상 플래시에 다운로드
eac run                         # 리셋부터 부팅, UART가 터미널에 연결
eac run --trace                 # 모든 레지스터 접근 로그, (unmodelled) 접근 표시
eac debug                       # 리셋에서 정지, GDB :1234
eac test                        # tests/test_*.py
```

armcc/armclang은 `--toolchain armclang --toolchain-path <bin>` 또는 `eac.yaml`의 `toolchain:`으로
바꿉니다. 컴파일러가 없으면 `eac build`가 어떤 실행 파일이 없는지 알려 주고, 만들어진 이미지가 요청한
컴파일러로 빌드되지 않았으면(Makefile이 `TOOLCHAIN`을 무시하는 경우) 실패로 끝냅니다.

펌웨어가 멈추거나 이상하면 `triage` 스킬이 먼저 "에뮬레이터 문제냐 펌웨어 문제냐"를 설계 원문
기준으로 판정합니다. 판정 전에는 어느 쪽도 고치지 않습니다.

## Renode로 실행

같은 칩, 같은 펌웨어, 같은 테스트를 Renode에서도 돌립니다. QEMU 빌드 없이 시작할 수 있고, Windows용
Renode 설치본도 있습니다.

```bash
eac doctor                      # renode 실행 파일 위치 확인 (~/.eac/config.json "renode")
eac run  --backend renode
eac test --backend renode       # 또는 EAC_BACKEND=renode
```

Renode는 시작할 때 `runtime/renode/EacPeriph.cs`를 컴파일하므로 약 5초가 더 걸립니다.

## armclang / armcc

`eac.yaml`에 `toolchain: armclang`(또는 `armcc`), `toolchain_path: <bin>`을 적거나 명령에
`--toolchain armclang --toolchain-path <bin>`을 줍니다. Arm 라이선스(회사 라이선스, Arm UBL)가 필요합니다.
Keil MDK Community 라이선스는 비상업용이라 회사 업무에는 맞지 않습니다.

펌웨어가 Arm Compiler에서 지켜야 할 것:

- 시작 코드는 `#if defined(__ARMCC_VERSION)`에서 스택을 `Image$$ARM_LIB_STACK$$ZI$$Limit`로 잡고
  `__main()`을 부릅니다(RW 복사와 ZI 초기화를 Arm C 라이브러리가 합니다). 그 밖에는 GNU 링커 심벌을 씁니다.
- scatter 파일의 `ARM_LIB_STACK`은 RAM 끝에 `EMPTY -<크기>`로 둡니다.
- 벡터 테이블은 다른 곳에서 참조하지 않으므로 `KEEP = vector_table`(armlink `--keep`)로 지킵니다.

### 라이선스 없이 확인한 범위와 회사에서 확인하는 법

CI는 `scripts/ac6check/`의 대역(stand-in)으로 Arm Compiler 경로를 매번 확인합니다. 진짜 armclang이
아니라 upstream clang(`__ARMCC_VERSION` 정의)과, scatter 파일을 GNU 링커 스크립트로 바꿔 ld.lld로
링크하고 `__main`을 대신하는 작은 스크립트입니다.

- 확인되는 것: 모든 소스가 armclang 모드로 컴파일됨, 시작 코드가 Arm Compiler 분기를 탐, 링커가 줘야 할
  심벌이 모두 있음, scatter 영역이 칩에 맞음, 그 이미지가 QEMU/Renode에서 테스트를 통과함
  (RS3100은 RTL cosim 11/11 MATCH까지).
- 확인 안 되는 것: armlink의 scatter 해석 자체, Arm C 라이브러리 동작, armlink 진단.

실제 컴파일러가 있는 PC에서 한 번 돌리면 나머지가 닫힙니다.

```bash
python scripts/compiler_check.py --toolchain armclang --toolchain-path "<armclang bin 폴더>"
python scripts/compiler_check.py --toolchain armcc    --toolchain-path "<armcc bin 폴더>"
```

예제 3개와 `eac new-fw`로 만든 펌웨어 3개를 그 컴파일러로 빌드하고 테스트합니다. 결과는
`compiler-check.txt`에 남습니다.
