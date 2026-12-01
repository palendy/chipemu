# 1. 설치와 설정

```bash
pip install -e <eac 플러그인 폴더>
eac doctor
```

`doctor`가 QEMU에 `eac` 머신이 없다고 하면 한 번만 빌드합니다(4코어 기준 약 10분).

```bash
apt-get source qemu            # Ubuntu 24.04: QEMU 8.2.2 (또는 download.qemu.org의 8.2.x tarball)
eac setup-qemu --qemu-src qemu-8.2.2+ds
```

- 빌드 패키지: `sudo apt-get install ninja-build meson pkg-config libglib2.0-dev libpixman-1-dev libfdt-dev flex bison python3-venv`.
  없으면 `setup-qemu`가 무엇이 없는지 알려 줍니다.
- venv에 eac를 설치했다면 QEMU configure가 쓰는 Python 패키지(distlib, meson)를 `setup-qemu`가 확인하고,
  없으면 설치하거나 시스템 Python으로 configure를 돌립니다. 최신 pip가 distlib를 일부만 넣어서 생기는
  "found no usable distlib" 실패를 막기 위한 것입니다.
- Debian의 `qemu_8.2.2+ds.orig.tar.xz`를 그냥 풀면 pc-bios 파일이 빠져 있어 빌드가 안 됩니다.
  `apt-get source`(패치까지 적용)나 QEMU 공식 tarball을 쓰십시오.

팀에서는 한 사람이 빌드한 바이너리를 공유하고 각자 `EAC_QEMU`만 지정하면 됩니다.

Claude Code 안에서는 `/eac:setup`가 위 과정을 대신 하고, 툴체인(gcc, armclang, armcc)
경로와 역할별 모델(추출, 모델링, 병렬 작업자, 반박 리뷰어)을 `~/.claude/rules/eac.md`에 기록합니다.
