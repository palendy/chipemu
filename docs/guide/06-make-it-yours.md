# 6. 내 팀에 맞게 고치기

구조는 pstack을 따릅니다([설계 근거](../architecture.md)).

- 플레이북 추가: `skills/emu-mode/playbooks/<제목>.md`를 `### 제목`으로 시작하고, `emu-mode`의
  Playbooks 목록에 제목을 추가합니다.
- 원칙 추가: `skills/principle-<이름>/SKILL.md`를 만들고 `emu-mode`의 Principles에 한 줄 색인을 답니다.
- 동작 모델 추가(DMA, WDT 등): Extend the runtime 플레이북. C 런타임과 `chipemu/roles.py`의 역할 순서가 같아야 합니다.

바꾼 뒤에는 항상:

```bash
python3 scripts/check_plugin.py     # 스킬 이름, 상호 참조, 플레이북 목록, 원칙 색인, 역할 순서
```

이 검사는 pstack이 하네스 트리를 CI로 검사하는 것과 같은 목적입니다. 문서끼리 어긋나는 것을
사람이 기억하지 않아도 되게 합니다.
