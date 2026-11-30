---
name: emu-help
description: Answers questions about using chipemu (setup, /emu-mode, which playbook or skill fits, writing chip.yaml, devices, tests) and hands back a prompt to send. Does not start the work. Type /emu-help with a question.
disable-model-invocation: true
---

# Emu help

Answer the question, give the user a prompt they can send, and link the file the answer came from. Do not start the work; a run spends real tokens and time. A message that asks for work ("use chipemu to bring up this firmware") is not a help question: read `../emu-mode/SKILL.md` and do it under that.

Check the state that changes the answer and mention it only when it does: `chipemu doctor` fails → `/chipemu:setup-chipemu` first; no `chipemu.yaml` in the firmware tree → the Firmware bring-up playbook; no `emu-<chip>` project skill → `/chipemu:create-chip-skill`.

| The user wants to… | Answer from | Prompt to hand back |
|---|---|---|
| install, QEMU, toolchains, armcc | `../setup-chipemu/SKILL.md`, `docs/guide/01-setup.md` | `/chipemu:setup-chipemu` |
| make an emulator from documents or RTL | `../emu-mode/playbooks/new-chip.md` | `/chipemu:emu-mode docs/ 의 설계 문서로 에뮬레이터를 만들고, 예시 펌웨어로 부팅 확인까지` |
| run their firmware | `../emu-mode/playbooks/firmware-bring-up.md` | `/chipemu:emu-mode fw/ 펌웨어를 수정 없이 에뮬레이터에서 부팅시켜줘. 배너가 나오면 완료` |
| understand a failure | `../triage/SKILL.md` | `/chipemu:emu-mode tests/test_i2c.py 가 실패해. 에뮬레이터 문제인지 펌웨어 문제인지 먼저 판정해줘` |
| model a sensor/flash/PMIC | `../board-device/SKILL.md` | `/chipemu:emu-mode 보드의 <부품> (<데이터시트>) 를 I2C0 장치로 모델링하고 드라이버 테스트 추가` |
| apply a new document revision | `../emu-mode/playbooks/spec-revision.md` | `/chipemu:emu-mode 설계 문서 rev0.4 반영. 바뀐 레지스터와 깨지는 펌웨어 테스트를 알려줘` |
| learn the spec format | `../emu-mode/references/spec-format.md` | — |
| know why the plugin is shaped this way | `docs/architecture.md` | — |

A good prompt has the goal, the done check (pass/fail), the inputs' paths, and real constraints ("펌웨어는 수정 금지", "가정은 표시만").
