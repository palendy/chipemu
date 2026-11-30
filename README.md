# chipemu: 칩이 나오기 전에 펌웨어를 돌려보는 에뮬레이터 생성기 (시제품 v0.2)

Arm Cortex-M / Cortex-A 칩의 설계 문서, IP-XACT, RTL을 주면 PC에서 돌아가는
칩 에뮬레이터를 만들고, 그 위에서 펌웨어를 **빌드 → 다운로드 → 실행 → 테스트 → 디버그**
할 수 있게 해 주는 Claude Code 플러그인입니다. mock 대신 실제 레지스터 맵과 인터럽트,
버스 트랜잭션을 가진 가상 칩에서 펌웨어를 검증하는 것이 목표입니다.

## 구조

```
 설계 문서 / IP-XACT / RTL
        │  (Claude가 읽고 정리: /chipemu:emu-mode → spec-from-docs / spec-from-rtl / model-ip)
        ▼
   chip.yaml + ip/*.yaml   ← 사람이 읽고 고칠 수 있는 단일 원천
        │  chipemu gen
        ├──► chip.emu.json        → QEMU "chipemu" 머신이 실행 시점에 읽음 (칩마다 QEMU 재빌드 없음)
        ├──► <chip>_regs.h        → 펌웨어용 레지스터 헤더 (에뮬레이터와 같은 원천)
        ├──► model-report.md      → 모델링 범위와 "추측(assumed)" 목록
        └──► renode/*.repl        → (실험적) Renode 플랫폼 파일

 펌웨어 ──build──► fw.elf ──flash──► flash.img ──run──► QEMU(chipemu) ◄──브리지──► PC의 Python 장치
                                                         │                      (I2C EEPROM, SPI NOR,
                                                       UART 콘솔 / GDB           eMMC 이미지, GPIO)
```

핵심 결정:

- **QEMU는 한 번만 빌드합니다.** `runtime/qemu/`의 범용 머신이 칩 사양(JSON)을 읽어
  CPU, 메모리, NVIC/GIC, 주변장치를 실행 시점에 조립합니다. 새 칩은 사양 파일만 있으면 됩니다.
- **동작은 "모델 + 역할(role)" 로 표현합니다.** 주변장치마다 C 코드를 생성하는 대신,
  검증된 동작 템플릿(uart, timer, gpio, i2c, spi, mmc, generic)에 칩 고유의 레지스터/필드를
  연결합니다. 예: `tx_data: DATA.DATA`, `irq_flag: INTSTAT.IF`.
- **보드의 외부 장치는 PC의 Python 객체입니다.** 펌웨어가 I2C/SPI/eMMC 컨트롤러를 조작하면
  트랜잭션이 소켓으로 넘어와 Python 장치가 응답합니다. 센서, PMIC, 오류 주입 등을 쉽게 만듭니다.
- **추측은 표시합니다.** 문서에 없는 값은 `assumed:` 로 남기고 보고서에 모아 확인받습니다.

## 설치 (Claude Code)

```text
/plugin marketplace add palendy/chipemu
/plugin install chipemu@chipemu
```

## 빠른 시작

```bash
pip install -e .                                  # chipemu CLI
chipemu setup-qemu --qemu-src <qemu-8.2.x 소스>    # 최초 1회 (Ubuntu: apt-get source qemu)

cd examples/firmware/demo_m4                      # Cortex-M4 예시 (demo_a53 은 Cortex-A53)
chipemu build                                     # 헤더 생성 + make (TOOLCHAIN=gcc)
chipemu flash                                     # 펌웨어를 가상 플래시에 다운로드
chipemu run                                       # 부팅, UART 콘솔이 터미널에 연결
chipemu test                                      # tests/test_*.py 자동 테스트
chipemu debug                                     # 리셋에서 정지, GDB :1234
```

툴체인 교체: `chipemu build --toolchain armclang --toolchain-path <bin 디렉터리>`
(또는 `chipemu.yaml`의 `toolchain:`). armcc(AC5)는 Cortex-M/AArch32 전용입니다.

## 명령

| 명령 | 하는 일 |
|---|---|
| `chipemu validate chip.yaml` | 주소 겹침, IRQ 범위, 필수 역할, 필드 겹침 검사 |
| `chipemu gen chip.yaml` | 에뮬레이터 사양, C 헤더, 보고서, Renode 파일 생성 |
| `chipemu import-ipxact comp.xml -o ip.yaml` | IP-XACT 레지스터 맵을 IP YAML로 |
| `chipemu rtl-scan rtl/*.sv` | RTL에서 레지스터 오프셋 후보 추출 |
| `chipemu build / flash / run / debug / test` | 펌웨어 개발 흐름 |
| `chipemu run --trace` | 모든 레지스터 접근 로그, 모델링 안 된 접근 표시 |
| `chipemu diff old.yaml new.yaml` | 설계 문서 개정 시 모델에서 바뀐 것 |
| `chipemu doctor` | CLI, QEMU, 툴체인 상태 점검 |

Claude Code 안에서는 `/chipemu:emu-mode <할 일>` 하나만 기억하면 됩니다. 구조는 Lauren Tan의 pstack을
따릅니다. 정문 모드 스킬 하나가 작업을 플레이북 10개 중 하나에 맞추고, 원칙 스킬 10개와 워크플로 스킬
(spec-from-docs, spec-from-rtl, model-ip, triage, board-device, swarm, interrogate-spec 등)을 단계에 맞춰
부릅니다. 하위 작업은 `emu-agent`에, 스펙 감사는 읽기 전용 `spec-auditor`에 맡깁니다.
분석과 대응표는 [docs/architecture.md](docs/architecture.md), 사용법은 [docs/guide/](docs/guide/README.md)에 있습니다.

| 진입점 | 용도 |
|---|---|
| `/chipemu:emu-mode` | 모든 작업의 정문 |
| `/chipemu:emu-help` | 어떤 플레이북/스킬을 쓸지 묻기 (작업은 시작 안 함) |
| `/chipemu:setup-chipemu` | QEMU, 툴체인, 역할별 모델 설정 |

## 이번 시제품에서 확인한 것 (Linux, QEMU 8.2.2, GCC)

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
| `chipemu test` 자동 테스트 | 통과 (약 0.3초) | 통과 (약 0.3초) |
| GDB: ISR 중단점, 백트레이스 | 확인 | 미확인 |

## 아직 안 된 것 / 확인 못 한 것

- **armclang / armcc 빌드**: 플래그와 scatter 파일은 넣었지만 라이선스가 없어 실행해 보지
  못했습니다. armlib 사용 시 semihosting 비활성화(`__use_no_semihosting`) 등 조정이 필요할 수 있습니다.
- **Renode**: 이 환경에서 Renode 실행이 막혀 있어 `.repl`은 CPU/메모리/GIC/NVIC/PL011까지만
  생성하고 실행해 보지 못했습니다. 커스텀 IP용 Renode 런타임은 다음 단계입니다.
- **Windows**: QEMU를 Windows(MSYS2)로 빌드해 배포하는 절차는 아직 만들지 않았습니다.
  Python 쪽은 Windows에서도 동작하도록 작성했지만 검증 전입니다.
- 범위 제한: GICv3, DMA, 클럭/전원 상태 모델, 다중 코어 부팅 시나리오, 타이밍(전송 지연)은 미지원.
  전송은 즉시 완료되며 `busy` 비트는 항상 0입니다.

## 디렉터리

```
.claude-plugin/plugin.json      플러그인 정의
skills/emu-mode/                정문 모드: SKILL.md, worker.md, playbooks/ 10개, references/
skills/principle-*/             원칙 10개 (한 원칙당 스킬 하나)
skills/<workflow>/              spec-from-docs, spec-from-rtl, model-ip, triage, board-device, swarm,
                                interrogate-spec, show-me-your-work, create/maintain-chip-skill,
                                setup-chipemu, emu-help
agents/                         emu-agent (위임), spec-auditor (읽기 전용 감사)
docs/architecture.md            pstack 분석과 chipemu 대응표
docs/guide/                     한국어 사용 가이드 6장
scripts/check_plugin.py         플러그인 구조 검사 (스킬 참조, 플레이북 목록, 원칙 색인, 역할 순서)
chipemu/                        Python 패키지 (사양, 생성기, 호스트 브리지, CLI)
runtime/qemu/                   QEMU에 넣는 범용 머신과 주변장치 런타임 (C)
examples/ip/                    재사용 IP 정의 6종
examples/chips/                 예시 칩 2종 (설계 문서 + chip.yaml)
examples/firmware/              공용 테스트 앱 + 칩별 포트, 장치 정의, 테스트
examples/inputs/                IP-XACT, RTL 가져오기 예시
```
