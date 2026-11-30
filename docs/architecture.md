# chipemu 구조: pstack에서 가져온 것과 바꾼 것

이 문서는 Lauren Tan(poteto)의 pstack(`cursor/plugins` 저장소의 `pstack/`, v0.15.49 기준)을
소스에서 분석한 결과와, 그 구조를 chipemu에 어떻게 옮겼는지 정리합니다.

## 1. pstack 해부

pstack은 "엄격하게 일하는 엔지니어 한 명"을 스킬 묶음으로 만든 플러그인입니다. 코드 한 줄 없이
마크다운만으로 에이전트의 작업 방식을 강제하는 것이 핵심이고, 구조는 다섯 층입니다.

| 층 | pstack 파일 | 역할 |
|---|---|---|
| 1. 정문(mode) | `skills/poteto-mode/SKILL.md` (110줄) | 유일한 진입점. 비협상 규칙(트리거 → 스킬 라우팅), 원칙 색인, 자율성 규칙, 서브에이전트 규칙, 답변 문체, 플레이북 목록 |
| 2. 플레이북 | `skills/poteto-mode/playbooks/*.md` (22개) | 작업 유형별 절차. "누가 무엇을 소유하는가" 한 줄, 번호 매긴 단계, 마지막에 `**Reply:**` 형식. 모드가 단계를 todo 목록에 그대로 복사 |
| 3. 위임 규칙 | `skills/poteto-mode/worker.md`, `agents/poteto-agent.md`, `agents/comment-sicko.md` | 모든 하위 에이전트 킥오프 첫 줄이 `Read <path>/worker.md`. 위임 전용 에이전트는 모드 스킬을 먼저 읽음. 전문 리뷰어 에이전트는 읽기 전용 |
| 4. 원칙 | `skills/principle-*/SKILL.md` (24개, 각 10~20줄) | 원칙 하나당 스킬 하나. 설명은 "Apply when ...". 모드에는 한 줄 색인만 두고, 적용할 때 본문을 읽게 함. 답변에서 어떤 원칙이 어떤 결정을 바꿨는지 밝히게 함 |
| 5. 워크플로/메타 | `swarm`, `arena`, `interrogate`, `architect`, `figure-it-out`, `show-me-your-work`, `setup-pstack`, `poteto-help`, `create-verification-skill` 등 | 단계(Phase A, B, C…)로 된 재사용 절차. 설정 스킬은 역할별 모델을 규칙 파일에 기록. 도움말은 사람용 라우터. 검증 스킬 생성기는 프로젝트 전용 스킬을 만들어 줌 |

관찰한 설계 장치:

- **자동 호출 차단.** 58개 스킬 중 57개가 `disable-model-invocation: true`. 모델이 아무 때나 스킬을
  골라 쓰지 못하게 하고, 정문 모드가 단계에 따라 부르게 함. 예외는 설정 스킬 하나.
- **트리거 → 스킬 표.** "Code → name the data shape first", "A number you measured → benchmark-checklist"처럼
  상황과 스킬을 한 줄로 묶음.
- **소유권 선언.** 플레이북 첫 줄이 "You own the design. Plan, review, verify."처럼 메인 에이전트가
  무엇을 직접 하고 무엇을 위임하는지 정함.
- **증거 기준.** "Inconclusive or wrong-surface is not a pass", 결과는 `PASS / ISSUES / BLOCKED`,
  판정은 `VERIFIED / NOT VERIFIED / INCONCLUSIVE`.
- **역할별 모델 설정의 외부화.** `setup-pstack`이 `~/.claude/rules/pstack-models.md`에 역할별 모델을
  쓰고, 모든 스킬은 그 줄을 읽되 없으면 기본값을 씀.
- **구조로 교훈 남기기.** 하네스 트리는 스크립트로 생성하고 CI가 최신 여부를 검사.
- **사람용 가이드.** `docs/guide/01~10`이 첫 작업부터 야간 실행까지 순서대로 안내.

## 2. chipemu로 옮긴 방식

pstack은 "범용 소프트웨어 엔지니어링"이 도메인이고, chipemu는 "실리콘 이전 펌웨어 검증"이
도메인입니다. 골격은 그대로 두고 내용을 도메인에 맞게 바꿨습니다.

| pstack | chipemu | 바꾼 점 |
|---|---|---|
| `poteto-mode` | `emu-mode` | 정문. 트리거는 "설계 입력 종류 → 추출 스킬", "펌웨어 실패 → triage" 같은 도메인 규칙 |
| 플레이북 22개 | 플레이북 10개 | 신규 칩, IP 추가, 설계 문서 개정 반영, 펌웨어 이식, 펌웨어 버그, 보드 장치 모델, 회귀 테스트, 조사, 실리콘 대조, 런타임 확장 |
| `worker.md` | `worker.md` | 생성 파일 직접 수정 금지, 모든 사실에 출처, 보고는 `PASS / ISSUES / BLOCKED` |
| `poteto-agent` | `emu-agent` | 위임 에이전트. 모드 스킬부터 읽음 |
| `comment-sicko` | `spec-auditor` | 읽기 전용 감사관. chip.yaml의 모든 값을 원문(문서 표, RTL 줄, IP-XACT)과 대조 |
| 원칙 24개 | 원칙 10개 | 도메인 원칙 7개(출처 인용, 단일 원천, 펌웨어가 보는 것만 모델링, 모르는 접근은 크게 드러내기, 에뮬레이터냐 펌웨어냐 먼저 판정, IP 재사용, 주변장치 하나씩 올리기) + pstack에서 가져온 3개(지렛대 만들기, 실제 산출물로 증명, 사람을 기다리지 않기) |
| `swarm`, `interrogate` | `swarm`, `interrogate-spec` | IP 블록마다 추출 작업자 하나. 스펙 해석이 갈리면 여러 모델이 반박하고, 펌웨어 탐침 실행으로 증명된 것만 남김 |
| `architect` | `model-ip` | 코드 경계 설계 대신 "이 IP에 어떤 동작 모델과 역할을 붙일지" 결정 |
| (없음) | `spec-from-docs`, `spec-from-rtl` | 입력 종류별 추출 절차 |
| (없음) | `triage` | 테스트 실패 시 에뮬레이터 결함인지 펌웨어 결함인지 판정 |
| (없음) | `board-device` | 센서, PMIC, 플래시 데이터시트로 PC 쪽 장치 모델 작성 |
| `show-me-your-work` | `show-me-your-work` | 그대로. 스펙 결정 기록(TSV) |
| `setup-pstack` | `setup-chipemu` | 모델 설정에 더해 QEMU 경로, 툴체인(gcc/armclang/armcc) 확인 후 규칙 파일 작성. `chipemu doctor`로 검증 |
| `poteto-help` | `emu-help` | 사람용 라우터. 작업을 시작하지 않고 보낼 프롬프트를 줌 |
| `create/maintain-verification-skill` | `create-chip-skill`, `maintain-chip-skill` | 칩마다 프로젝트 전용 `emu-<chip>` 스킬과 주변장치별 기능 지도를 생성하고, 설계 문서가 바뀌면 지도를 갱신 |
| 하네스 생성 + CI 검사 | `scripts/check_plugin.py` | 프런트매터, 스킬 간 참조, 모드의 플레이북 목록과 실제 파일, 원칙 색인과 원칙 스킬이 일치하는지 검사 |
| `docs/guide/` | `docs/guide/` | 한국어 가이드 6장 |

가져오지 않은 것과 이유:

- Cursor 전용 기능(자동화, Bugbot, 클라우드 에이전트)과 Cursor용 하네스 생성: chipemu는 Claude Code를 직접 대상으로 함.
- PR 운영 플레이북(babysit, shipping, autopilot): 펌웨어 팀의 저장소 운영 방식이 정해지면 추가할 영역. 지금은 범위 밖.
- 글쓰기 스킬(unslop, technical-writing, no-comments): 모드의 "답변 쓰기" 규칙으로 축약.

## 3. 결정과 근거

- **정문 하나.** 사용자는 `/chipemu:emu-mode <할 일>`만 기억하면 됩니다. pstack에서 가장 효과가
  큰 장치가 이것이라고 판단했습니다. 나머지 스킬은 모드가 단계에 따라 부릅니다.
- **스킬은 마크다운, 판단이 필요 없는 일은 CLI.** pstack의 "Build the Lever" 원칙대로, 반복 작업은
  `chipemu` 명령(validate, gen, diff, doctor, test)으로 만들고 스킬은 그 명령을 언제 왜 쓰는지만 적습니다.
- **원칙 수를 줄임.** 24개를 그대로 옮기면 펌웨어 엔지니어에게 맞지 않는 항목(타입 시스템, React 등)이
  섞입니다. 도메인에서 실제로 결정을 바꾸는 것만 남겼습니다.

## 4. v0.3에서 더한 것: 실제 칩과 두 번째 실행기

- **SVD가 단일 원천의 일부.** `svd:`를 쓰면 주변장치, 레지스터, 필드, 리셋값을 SVD에서 읽고, chip.yaml의
  같은 이름 항목이 그 위에 덮입니다. chip.yaml에 남는 것은 동작 모델, 역할, IRQ 번호, 메모리 맵,
  그리고 SVD가 틀린 곳(출처와 함께 `assumed:`)뿐입니다. STM32F407에서 SVD 오류 세 가지(USART SR 리셋값,
  rc_w0 비트, FPU/우선순위 비트 수)를 실제 ST 예제가 멈추는 지점에서 찾았습니다.
- **역할 확장 세 가지.** `mirrors`(제어 비트를 따라가는 상태 비트: PLL ready 등), `irq_sources`(모델이
  모르는 추가 인터럽트 조건), `w0c`(0을 써서 지우는 플래그). 모두 두 실행기에 같은 의미로 구현했습니다.
- **`model: host`.** 역할로 표현할 수 없는 상태 기계는 Python 클래스 하나(`chipemu/host/models/`)로
  씁니다. 에뮬레이터는 레지스터 읽기/쓰기를 브리지로 넘기고, 모델은 IRQ 선 상태를 돌려줍니다. PC 쪽
  이벤트(버튼 누름)는 비동기 소켓으로 에뮬레이터에 알립니다. STM32 I2C v1과 EXTI가 이 방식입니다.
- **Renode 런타임.** `runtime/renode/ChipEmuPeriph.cs`는 QEMU 런타임과 같은 JSON, 같은 브리지 프로토콜을
  씁니다. Renode가 `include`할 때 컴파일하므로 Renode 재빌드가 없습니다. 역할 순서는
  `chipemu/roles.py`, QEMU 헤더, C#에서 같아야 하며 `scripts/check_plugin.py`가 검사합니다.
- **정문 모드 실증.** 플러그인만 설치한 새 Claude 세션에 일부러 함정(IRQ 번호 모순, 극성이 반대인
  상태 비트, 클럭 분주)을 넣은 가상 칩 데이터시트를 주고, 사람 개입 없이 칩 정의, 펌웨어, 테스트까지
  만들게 한 뒤 결과를 따로 검증했습니다. 결과는 README의 "확인한 것"에 있습니다.
