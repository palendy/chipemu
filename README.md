# EAC (Emulate Any Chip): 칩이 나오기 전에 펌웨어를 돌려보는 에뮬레이터 생성기 (v0.5)

Arm Cortex-M / Cortex-A 칩의 설계 문서, IP-XACT, RTL을 주면 PC에서 돌아가는
칩 에뮬레이터를 만들고, 그 위에서 펌웨어를 **빌드 → 다운로드 → 실행 → 테스트 → 디버그**
할 수 있게 해 주는 Claude Code 플러그인입니다. mock 대신 실제 레지스터 맵과 인터럽트,
버스 트랜잭션을 가진 가상 칩에서 펌웨어를 검증하는 것이 목표입니다.

## 구조

```
 설계 문서 / IP-XACT / RTL
        │  (Claude가 읽고 정리: /eac:emu-mode → spec-from-docs / spec-from-rtl / model-ip)
        ▼
   chip.yaml + ip/*.yaml   ← 사람이 읽고 고칠 수 있는 단일 원천
        │  eac gen
        ├──► chip.emu.json        → QEMU "eac" 머신이 실행 시점에 읽음 (칩마다 QEMU 재빌드 없음)
        ├──► <chip>_regs.h        → 펌웨어용 레지스터 헤더 (에뮬레이터와 같은 원천)
        ├──► model-report.md      → 모델링 범위와 "추측(assumed)" 목록
        └──► renode/*.repl, .resc → Renode 플랫폼 (같은 JSON을 C# 런타임이 읽음)

 펌웨어 ──build──► fw.elf ──flash──► flash.img ──run──► QEMU(eac) 또는 Renode ◄──브리지──► PC의 Python 장치
                                                         │                      (I2C EEPROM, SPI NOR,
                                                       UART 콘솔 / GDB           eMMC 이미지, GPIO)
```

핵심 결정:

- **QEMU는 한 번만 빌드합니다.** `runtime/qemu/`의 범용 머신이 칩 사양(JSON)을 읽어
  CPU, 메모리, NVIC/GIC, 주변장치를 실행 시점에 조립합니다. 새 칩은 사양 파일만 있으면 됩니다.
- **동작은 "모델 + 역할(role)" 로 표현합니다.** 주변장치마다 C 코드를 생성하는 대신,
  검증된 동작 템플릿(uart, timer, gpio, i2c, spi, mmc, generic)에 칩 고유의 레지스터/필드를
  연결합니다. 예: `tx_data: DATA.DATA`, `irq_flag: INTSTAT.IF`. 역할로 안 되는 상태 기계
  (STM32 I2C v1, EXTI 등)는 `model: host`로 PC의 Python 모델이 맡습니다. 에뮬레이터 재빌드가 없습니다.
- **공개된 벤더 데이터를 그대로 씁니다.** CMSIS-SVD를 `svd:`로 읽고, chip.yaml에는 SVD가 말하지 않는
  것(동작 모델, 인터럽트 번호, SVD 오류 정정)만 적습니다.
- **실행기는 두 가지입니다.** QEMU 8.2(범용 머신 C 코드)와 Renode 1.15(같은 사양을 읽는 C# 주변장치).
  같은 테스트가 양쪽에서 통과해야 회귀 통과입니다.
- **보드의 외부 장치는 PC의 Python 객체입니다.** 펌웨어가 I2C/SPI/eMMC 컨트롤러를 조작하면
  트랜잭션이 소켓으로 넘어와 Python 장치가 응답합니다. 센서, PMIC, 오류 주입 등을 쉽게 만듭니다.
- **추측은 표시합니다.** 문서에 없는 값은 `assumed:` 로 남기고 보고서에 모아 확인받습니다.
- **RTL이 있으면 RTL이 심판입니다.** `eac test --record`로 펌웨어 실행을 기록하고 `eac cosim`으로
  RTL 시뮬레이션(cocotb + Icarus/Verilator)에 그대로 재생합니다. 레지스터 값, 인터럽트, GPIO, 그리고
  I2C/SPI/UART 핀의 비트 단위 트랜잭션까지 에뮬레이터와 같아야 MATCH입니다.

## 설치 (Claude Code)

```text
/plugin marketplace add palendy/eac
/plugin install eac@eac
```

## 빠른 시작

```bash
pip install -e .                                  # eac CLI
eac setup-qemu --qemu-src <qemu-8.2.x 소스>    # 최초 1회 (Ubuntu: apt-get source qemu)

cd examples/firmware/demo_m4                      # Cortex-M4 예시 (demo_a53 은 Cortex-A53)
eac build                                     # 헤더 생성 + make (TOOLCHAIN=gcc)
eac flash                                     # 펌웨어를 가상 플래시에 다운로드
eac run                                       # 부팅, UART 콘솔이 터미널에 연결
eac test                                      # tests/test_*.py 자동 테스트
eac debug                                     # 리셋에서 정지, GDB :1234
eac test --backend renode                     # 같은 테스트를 Renode에서 (renode 경로는 doctor가 찾음)
```

내 칩으로 바로 시작하기 (칩 정의 `chip.yaml`이 있으면):

```bash
eac new-fw path/to/chip.yaml -o firmware/bringup  # 칩 정의에서 펌웨어 프로젝트 생성
cd firmware/bringup && eac build && eac test     # "hello from <chip>" 이 나오면 통과
eac build --toolchain armclang --toolchain-path <armclang bin>   # 같은 프로젝트를 Arm Compiler로
```

RTL만 있는 칩 예시(RS3100, Cortex-M3, OpenCores IP):

```bash
python3 examples/rtl/rs3100/fetch_ip.py          # OpenCores IP를 고정 커밋으로 받음
cd examples/acceptance/rs3100/firmware/bringup
eac build && eac test                            # 11 passed (QEMU), --backend renode 도 11 passed
eac test --record && eac cosim                   # 같은 실행을 RTL에 재생: 11 x MATCH
```

실제 칩 예시(ST STM32F4-Discovery, ST 예제 펌웨어 무수정):

```bash
cd examples/firmware/stm32f4_discovery
python3 fetch_vendor.py      # ST SVD, CMSIS, HAL, 예제 소스를 받음 (저장소에는 넣지 않음)
make && eac test         # 8개 ST 예제가 LED, UART, I2C, SPI, EXTI로 통과하는지
```

툴체인 교체: `eac build --toolchain armclang --toolchain-path <bin 디렉터리>`
(또는 `eac.yaml`의 `toolchain:`). armcc(AC5)는 Armv7-M 이하 Cortex-M과 AArch32 전용입니다.
펌웨어 Makefile이 eac 공용 규칙(`include $(EAC_MK)`)을 쓰면 gcc, armclang, armcc가 한 파일로 빌드됩니다.

## 명령

| 명령 | 하는 일 |
|---|---|
| `eac validate chip.yaml` | 주소 겹침, IRQ 범위, 필수 역할, 필드 겹침 검사 |
| `eac new-fw chip.yaml -o DIR` | 칩 정의에서 펌웨어 프로젝트 생성 (Makefile, link.ld + scatter, startup, UART hello, 첫 테스트) |
| `eac gen chip.yaml` | 에뮬레이터 사양, C 헤더, 보고서, Renode 파일 생성 |
| `eac import-ipxact comp.xml -o ip.yaml` | IP-XACT 레지스터 맵을 IP YAML로 |
| `eac rtl-scan rtl/*.sv` | RTL에서 레지스터 오프셋 후보 추출 |
| `eac build / flash / run / debug / test` | 펌웨어 개발 흐름 (`--backend qemu\|renode`) |
| `eac run --trace` | 모든 레지스터 접근 로그, 모델링 안 된 접근 표시 |
| `eac diff old.yaml new.yaml` | 설계 문서 개정 시 모델에서 바뀐 것 |
| `eac test --record` | 테스트마다 레지스터 접근, 인터럽트, GPIO, 버스 트랜잭션 기록 |
| `eac cosim [--sim icarus\|verilator]` | 기록을 칩 RTL에 재생해 값과 핀 신호 대조 (MATCH/DIFF 보고서) |
| `eac doctor` | CLI, QEMU, 툴체인, cosim 도구 상태 점검 |

Claude Code 안에서는 `/eac:emu-mode <할 일>` 하나만 기억하면 됩니다. 구조는 Lauren Tan의 pstack을
따릅니다. 정문 모드 스킬 하나가 작업을 플레이북 11개 중 하나에 맞추고, 원칙 스킬 10개와 워크플로 스킬
(spec-from-docs, spec-from-rtl, model-ip, cosim, triage, board-device, swarm, interrogate-spec 등)을 단계에 맞춰
부릅니다. 하위 작업은 `emu-agent`에, 스펙 감사는 읽기 전용 `spec-auditor`에 맡깁니다.
분석과 대응표는 [docs/architecture.md](docs/architecture.md), 사용법은 [docs/guide/](docs/guide/README.md)에 있습니다.

| 진입점 | 용도 |
|---|---|
| `/eac:emu-mode` | 모든 작업의 정문 |
| `/eac:emu-help` | 어떤 플레이북/스킬을 쓸지 묻기 (작업은 시작 안 함) |
| `/eac:setup` | QEMU, 툴체인, 역할별 모델 설정 |

## v0.5에서 확인한 것: 현업에 바로 적용하기

목표는 "칩 정의가 있으면 그날 바로 펌웨어를 돌린다"와 "회사 컴파일러(armclang/armcc)로 빌드한
이미지가 그대로 돈다"였습니다.

| 항목 | 결과 |
|---|---|
| `eac new-fw`: 칩 정의 → 펌웨어 프로젝트 | M3(RS3100), M4, M33(NX2200), A53, A7, STM32F407에서 생성 즉시 빌드, QEMU/Renode 첫 테스트 통과 |
| Arm Compiler 경로 (라이선스 없는 대역, `scripts/ac6check`) | demo_m4, demo_a53, RS3100이 armclang 모드로 빌드되어 QEMU/Renode 통과. RS3100은 그 이미지로 RTL cosim 11/11 MATCH |
| 대역이 찾은 실제 버그 | demo_a53 시작 코드가 armclang에서 GNU 링커 심벌 `__stack_top`을 써서 armlink 링크가 실패했을 것 (수정) |
| `eac build` 안전장치 | 없는 컴파일러는 실행 파일 이름으로 알려 줌. `TOOLCHAIN`을 무시하는 Makefile이나 남은 오브젝트로 엉뚱한 컴파일러 이미지가 나오면 실패 처리 |
| 칩 정의로 새로 표현되는 것 | NVIC 우선순위 비트, MPU 유무, 읽으면 0인 미매핑 창(`kind: raz`), 레지스터 쓰기 소프트웨어 리셋(키, 원인 비트, 전원 리셋에만 지워지는 레지스터) |
| RS3100에 반영 | RTL대로 3비트 우선순위, MPU 없음, 0x4000_6000~ 미매핑 창 읽기 0, SWRST 키 리셋 후 RSTSTAT.SW=1, SCRATCH 유지. QEMU/Renode 양쪽 확인 |
| cosim 기록 | Renode 실행기에서도 `eac test --record` 가능. Renode 기록으로 RS3100 cosim 11/11 MATCH |
| Renode Cortex-A7 | Renode에 A7 타입이 없어 실패하던 것을 같은 아키텍처 코어로 실행하도록 수정 |
| 새 사용자 재현 | 플러그인만 가진 새 Claude 세션이 RS3100용 armclang 펌웨어(배너, 타이머 IRQ LED, SWRST)를 `eac new-fw`부터 만들어 QEMU/Renode 3/3, 고장 펌웨어 11/11 검출, RTL cosim 3/3 MATCH (125턴, 사람 개입 없음) |
| 그 재현이 찾은 것 (수정) | Renode가 SWRST 쓰기 뒤 명령을 더 실행함 → 쓰기 즉시 CPU 정지. 기록에 시스템 리셋 표시, 리셋 생성기 없는 cosim top은 리포트가 원인을 짚음. 모든 블록에 `<P>_CLOCK_HZ`. new-fw가 16550 분주비를 설정 |

회사에서 실제 armclang/armcc로 마지막 확인 한 번: `python scripts/compiler_check.py --toolchain armclang
--toolchain-path <bin>` (예제 3개와 `eac new-fw` 펌웨어 3개를 그 컴파일러로 빌드하고 테스트, 결과 파일 생성).

## v0.4에서 확인한 것: RTL이 칩이 되고, 칩이 에뮬레이터가 되고, RTL과 대조된다

[RS3100](examples/rtl/rs3100/README.md)은 RTL과 보드 문서만 있는 Cortex-M3 칩입니다.

- 구성: OpenCores uart16550, i2c, simple_spi, gpio와 자체 sysctrl, 타이머, 인터커넥트.
- 플러그인만 설치한 새 Claude 세션에 이 RTL과 보드 문서를 주고 `/eac:emu-mode`로 일을 시켰습니다.
- 시킨 일: 칩 정의, 부팅 펌웨어, UART/타이머/I2C EEPROM/NACK/SPI NOR 테스트.
- 사람의 답은 없었습니다.

| 항목 | 결과 |
|---|---|
| 칩 정의 | chip.yaml + IP 6개, 모든 값에 RTL `file:line`, 추측 44건을 팀별로 정리 |
| 테스트 | 11개 (요구 동작마다 반대 사례 포함), QEMU 11/11, Renode 11/11 |
| `eac cosim` (같은 실행을 RTL에 재생) | 11/11 MATCH |
| 펌웨어 실수 8종(클럭 미활성, STOP 뒤 RXACK 읽기 등) | 에뮬레이터에서 모두 잡힘 |
| 독립 재실행 (이 저장소 위치에서) | QEMU 11/11, Renode 11/11, cosim 11/11 MATCH |

RTL 대조에서 나온 실제 차이는 모두 에뮬레이터에 반영했습니다. 반영 전에는 에뮬레이터가 실리콘 버그를
숨기고 있었습니다.

1. **I2C SR.BUSY:** RTL은 START부터 STOP까지 1인데 에뮬레이터에는 없었습니다. `bus_busy` 역할을 추가했습니다.
2. **STOP 뒤 RXACK:** 이 i2c 코어는 STOP이 나오면 RXACK를 지웁니다.
   - STA|WR|STO 한 번에 보내고 RXACK를 보는 펌웨어는 실리콘에서 없는 장치도 ACK로 봅니다.
   - `stop_clears_nack`를 추가했고, 이제 그 펌웨어는 에뮬레이터에서도 틀립니다.
3. **읽기 뒤 RXACK:** 읽기 뒤 RXACK는 마스터가 보낸 ACK 비트입니다. 새 세션이 cosim으로 찾았습니다.
   `send_nack` 역할과 `read_sets_nack`을 추가했습니다.

그 밖에 이번에 추가한 것:

- **런타임(두 실행기):** 16550 표준 모델, 레지스터 뱅크, 같은 오프셋의 읽기 전용/쓰기 전용 쌍,
  `clears`, AND mirror, `clock_gate`, one-shot이 EN을 끄는 타이머.
- **검증된 IP 정의:** [ip-library/opencores](ip-library/README.md).
- **스킬과 플레이북:** cosim 스킬, RTL cross-check 플레이북, [가이드 7장](docs/guide/07-check-against-rtl.md).
- **CI:** Linux에서 RS3100 cosim을 돌립니다.

이름은 이번에 chipemu에서 EAC(Emulate Any Chip)로 바꿨습니다.

## v0.3까지 확인한 것 (Linux, QEMU 8.2.2, Renode 1.15.3, GCC 13)

예시 칩 두 개(설계 문서에서 만든 가상 칩):

| 항목 | DM4100 (Cortex-M4) | DA5300 (Cortex-A53, EL3) |
|---|---|---|
| 설계 문서 → chip.yaml → 검증/생성 | 확인 | 확인 |
| 플래시 이미지로 리셋 부팅 | 확인 | 확인 (XIP NOR, RVBAR=0) |
| 타이머 인터럽트 (NVIC / GICv2) + GPIO LED | 확인 | 확인 |
| GPIO 입력 (PC에서 버튼 입력) | 확인 | 확인 |
| I2C EEPROM 읽기/쓰기, 없는 주소 NACK | 확인 | 확인 |
| SPI NOR JEDEC ID / 읽기 | 확인 | 확인 |
| eMMC 초기화, EXT_CSD, 블록 읽기/쓰기 (이미지 파일) | 확인 | 확인 |
| UART 셸 입출력 (자동 테스트에서 명령 전송) | 확인 | 확인 |
| `eac test` QEMU / Renode | 통과 / 통과 | 통과 / 통과 |
| GDB: ISR 중단점, 백트레이스 | 확인 | 확인 (timer_ack ← timer0_isr ← irq_handler ← irq_entry) |

실제 칩 (ST STM32F407, STM32F4-Discovery). 칩 정의는 ST가 공개한 SVD에서 오고, 펌웨어는 ST의
STM32CubeF4 예제를 **한 줄도 고치지 않고** 빌드했습니다. 판정 기준은 각 예제 readme의 LED 규칙과
PC 쪽 상대 장치가 실제로 받은 데이터입니다.

| ST 예제 | 확인한 것 | QEMU | Renode |
|---|---|---|---|
| TIM_TimeBase | TIM3 인터럽트로 LED4가 1초 주기 (0.999~1.000초 측정) | 통과 | 통과 |
| GPIO_EXTI | PC에서 User 버튼 누름 → EXTI0 → LED 4개 토글 | 통과 | 통과 |
| UART_TwoBoards_ComPolling / ComIT | 보낸 문장이 PC에 그대로, PC가 돌려준 문장을 펌웨어가 비교 후 성공 LED | 통과 | 통과 |
| I2C_TwoBoards_ComPolling / ComIT (10비트 주소) | 상대 보드가 받은 바이트 수와 내용, 회신 후 성공 LED | 통과 | 통과 |
| SPI_FullDuplex_ComPolling / ComIT | 전이중 교환 데이터, 성공 LED | 통과 | 통과 |

이 과정에서 드러난 SVD 오류(USART SR 리셋값, rc_w0 비트, FPU 유무)는 chip.yaml에 출처와 함께
`assumed:`로 고쳐 두었습니다.

armclang 대체 검증: armclang의 프런트엔드인 LLVM clang에 armclang과 같은 플래그를 주고 ld.lld로 링크한
demo_m4가 에뮬레이터에서 `ALL TESTS PASSED`를 출력합니다. armlink와 scatter 파일, armcc(AC5)는
라이선스가 없어 실행하지 못했습니다.

정문 모드 실증(사람 개입 없음): 플러그인만 설치한 새 Claude 세션에 가상 칩 NX2200(Cortex-M33)의
데이터시트 한 장을 주고 "칩 정의, 부팅 펌웨어, 테스트까지"를 시켰습니다. 125턴 동안 질문 없이
chip.yaml, IP 5개, GCC 펌웨어, 테스트 6개, 칩 전용 스킬을 만들었고, 따로 돌려 보니 QEMU와 Renode에서
모두 통과했습니다. 데이터시트에 숨겨 둔 함정 네 가지(인터럽트 번호 모순, 극성이 반대인 상태 비트 두 개,
PCLK 분주)를 모두 잡았고, 그중 하나는 EAC 런타임의 실제 빈틈이었습니다. 그 빈틈은 반전 바인딩
(`!REG.FIELD`)과 one-shot 타이머 재시작 버그 수정으로 메웠고, 결과물은
[examples/acceptance/nx2200](examples/acceptance/nx2200/README.md)에 있습니다.

회귀 전체(v0.4): 두 실행기에서 각각 28개 테스트 통과(demo_m4 1, demo_a53 1, STM32F4 ST 예제 8,
NX2200 7, RS3100 11). RS3100 11개는 RTL 대조까지 MATCH입니다. Windows(MSYS2로 빌드한 QEMU)에서도
GitHub Actions로 Cortex-M 예제가 통과합니다.

## 아직 안 된 것 / 확인 못 한 것

- **armcc / armclang 실물**: 라이선스가 있는 PC에서 `scripts/compiler_check.py`를 한 번 돌려야 닫힙니다.
  라이선스 없는 대역으로 확인한 범위와 안 되는 범위는 [가이드 4장](docs/guide/04-firmware.md)에 있습니다.
  Arm C 라이브러리의 stdio나 `exit`를 쓰면 semihosting 호출이 생기니 `__use_no_semihosting`과
  retarget 함수를 넣으십시오.
- **Windows**: GitHub Actions(windows-latest, MSYS2로 QEMU 빌드)에서 Cortex-M 예제 테스트가 통과합니다.
  Renode와 cosim은 Linux에서만 확인했습니다.
- **cosim의 범위**:
  - CPU는 시뮬레이션하지 않고 주변장치 버스 포트부터 재생합니다. CPU 코어와 AHB 브리지는 대상이 아닙니다.
  - 기록은 QEMU와 Renode 모두 됩니다. Renode 기록의 시각은 Renode 동기화 단위로 거칩니다(값 대조에는 영향 없음).
  - Icarus는 약 2만 사이클/초라 25ms짜리 테스트에 몇 분이 걸립니다. Verilator(`--sim verilator`, 5.020)로도
    같은 기록이 MATCH임을 개발용 RS3100 펌웨어 하나로 확인했습니다.
  - 전송 시간과 baud 정확도는 에뮬레이터가 모델링하지 않습니다. cosim의 "RTL에서 시간이 걸린 곳" 표가
    그 정보를 대신 줍니다.
- 범위 제한: GICv3, DMA, 클럭 트리(클럭은 고정값), 다중 코어 부팅, 전송 지연은 미지원.
  전송은 즉시 완료되고 `busy`는 항상 0입니다. Renode에서는 시작에 약 5초가 더 걸립니다(C# 컴파일).

## 디렉터리

```
.claude-plugin/plugin.json      플러그인 정의
skills/emu-mode/                정문 모드: SKILL.md, worker.md, playbooks/ 11개, references/
skills/principle-*/             원칙 10개 (한 원칙당 스킬 하나)
skills/<workflow>/              spec-from-docs, spec-from-rtl, model-ip, cosim, triage, board-device, swarm,
                                interrogate-spec, show-me-your-work, create/maintain-chip-skill,
                                setup, emu-help
agents/                         emu-agent (위임), spec-auditor (읽기 전용 감사)
docs/architecture.md            pstack 분석과 eac 대응표
docs/guide/                     한국어 사용 가이드 7장
scripts/check_plugin.py         플러그인 구조 검사 (스킬 참조, 플레이북 목록, 원칙 색인, 역할 순서)
scripts/regress.sh              회귀 전체 (예제, Arm Compiler 대역 경로, new-fw 행렬), CI와 같음
scripts/ac6check/               라이선스 없이 Arm Compiler 6 경로를 확인하는 대역 armclang/armlink
scripts/compiler_check.py       실제 armclang/armcc로 한 번에 확인 (라이선스 있는 PC에서)
eac/data/toolchain.mk           펌웨어 공용 빌드 규칙 (gcc / armclang / armcc)
eac/                            Python 패키지 (사양, 생성기, 호스트 브리지, CLI, cosim)
runtime/qemu/                   QEMU에 넣는 범용 머신과 주변장치 런타임 (C)
runtime/renode/                 같은 사양을 읽는 Renode 주변장치 (C#, Renode가 로드 시 컴파일)
eac/host/models/                model: host 용 Python 모델 (registers, stm32_i2c_v1, stm32_exti)
eac/cosim/                      eac cosim: cocotb 재생기 (버스 BFM, I2C/SPI/UART 핀 모델)
ip-library/                     RTL과 대조한 재사용 IP 정의 (OpenCores uart16550, i2c, simple_spi, gpio)
.github/workflows/ci.yml        Linux(QEMU+Renode)와 Windows(MSYS2 QEMU) 회귀
examples/ip/                    재사용 IP 정의 6종
examples/chips/                 예시 칩 3종 (설계 문서 칩 2종 + ST STM32F407 SVD 기반)
examples/firmware/              공용 테스트 앱 + 칩별 포트, 장치 정의, 테스트
examples/inputs/                IP-XACT, RTL 가져오기 예시
examples/rtl/rs3100/             RTL만 있는 예시 칩 (자체 RTL + OpenCores IP 가져오기 스크립트, 보드 문서)
examples/acceptance/nx2200/     정문 모드 실증 결과 (데이터시트 → 칩, 펌웨어, 테스트)
examples/acceptance/rs3100/     정문 모드 실증 결과 (RTL → 칩, 펌웨어, 테스트, RTL 대조)
```
