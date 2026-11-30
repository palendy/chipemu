# 1. 설치와 설정

```bash
pip install -e <chipemu 플러그인 폴더>
chipemu doctor
```

`doctor`가 QEMU에 `chipemu` 머신이 없다고 하면 한 번만 빌드합니다(4코어 기준 약 10분).

```bash
apt-get source qemu            # Ubuntu 24.04: QEMU 8.2.2
chipemu setup-qemu --qemu-src qemu-8.2.2+ds
```

팀에서는 한 사람이 빌드한 바이너리를 공유하고 각자 `CHIPEMU_QEMU`만 지정하면 됩니다.

Claude Code 안에서는 `/chipemu:setup-chipemu`가 위 과정을 대신 하고, 툴체인(gcc, armclang, armcc)
경로와 역할별 모델(추출, 모델링, 병렬 작업자, 반박 리뷰어)을 `~/.claude/rules/chipemu.md`에 기록합니다.
