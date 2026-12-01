#!/usr/bin/env bash
# EAC regression: what CI runs on Linux, runnable locally.
#   scripts/regress.sh [examples|ac6|newfw|all] [--no-renode]
#
#   examples  every example firmware: eac build (gcc) + eac test on QEMU and Renode
#   ac6       the Arm Compiler 6 path through the ac6check stand-in (clang + ld.lld,
#             see scripts/ac6check/README.md): build with --toolchain armclang, test
#   newfw     eac new-fw for every example chip, then gcc and armclang builds + tests
# Needs: arm-none-eabi-gcc, aarch64-linux-gnu-gcc, clang, ld.lld, QEMU with the eac
# machine, Renode (unless --no-renode); examples/firmware/stm32f4_discovery/fetch_vendor.py
# and examples/rtl/rs3100/fetch_ip.py already run.
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WHAT="${1:-all}"
BACKENDS="qemu renode"
[ "${2:-}" = "--no-renode" ] && BACKENDS="qemu"
AC6="$ROOT/scripts/ac6check"
WORK="${EAC_REGRESS_DIR:-$(mktemp -d)}"
pass=0; fail=0; failed=()

run() {   # run <label> <dir> <command...>
  local label="$1" dir="$2"; shift 2
  if (cd "$dir" && "$@") >"$WORK/log.txt" 2>&1; then
    pass=$((pass + 1)); echo "ok    $label"
  else
    fail=$((fail + 1)); failed+=("$label"); echo "FAIL  $label"
    grep -E "^(FAIL|ERROR) " "$WORK/log.txt" | sed 's/^/      /'; tail -20 "$WORK/log.txt" | sed 's/^/      /'
  fi
}

build_and_test() {   # build_and_test <label> <dir> <toolchain args...>
  local label="$1" dir="$2"; shift 2
  run "$label build" "$dir" eac build "$@" || return
  for b in $BACKENDS; do run "$label test/$b" "$dir" eac test --backend "$b"; done
}

EXAMPLES="firmware/demo_m4 firmware/demo_a53 firmware/stm32f4_discovery acceptance/nx2200/firmware/bringup acceptance/rs3100/firmware/bringup"
CHIPS="examples/chips/demo_m4/chip.yaml examples/chips/demo_a53/chip.yaml examples/chips/stm32f407/chip.yaml examples/acceptance/nx2200/chip.yaml examples/acceptance/rs3100/chip.yaml"

if [ "$WHAT" = examples ] || [ "$WHAT" = all ]; then
  for d in $EXAMPLES; do build_and_test "gcc      $d" "$ROOT/examples/$d" --toolchain gcc; done
fi
if [ "$WHAT" = ac6 ] || [ "$WHAT" = all ]; then
  for d in firmware/demo_m4 firmware/demo_a53 acceptance/rs3100/firmware/bringup; do
    build_and_test "armclang $d" "$ROOT/examples/$d" --toolchain armclang --toolchain-path "$AC6"
    (cd "$ROOT/examples/$d" && eac build --toolchain gcc >/dev/null 2>&1)   # leave the gcc build behind
  done
fi
if [ "$WHAT" = newfw ] || [ "$WHAT" = all ]; then
  for c in $CHIPS; do
    n=$(basename "$(dirname "$c")")
    out="$WORK/newfw/$n"
    rm -rf "$out"
    run "new-fw   $n" "$ROOT" eac new-fw "$c" -o "$out" || continue
    build_and_test "new-fw   $n gcc" "$out" --toolchain gcc
    build_and_test "new-fw   $n armclang" "$out" --toolchain armclang --toolchain-path "$AC6"
  done
fi

echo "---- $pass passed, $fail failed"
for f in "${failed[@]}"; do echo "  failed: $f"; done
[ "$fail" = 0 ]
