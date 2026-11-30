#!/bin/sh
# Install the eac runtime into a QEMU source tree (tested with 8.2.x).
# Usage: install.sh <qemu-src-dir>
set -eu
Q=${1:?usage: install.sh <qemu-src-dir>}
HERE=$(cd "$(dirname "$0")" && pwd)
# trees set up by the prototype (named chipemu): drop its machine
if grep -q "subdir('chipemu')" "$Q/hw/arm/meson.build"; then
  sed -i "/subdir('chipemu')/d" "$Q/hw/arm/meson.build"
  rm -rf "$Q/hw/arm/chipemu"
fi
mkdir -p "$Q/hw/arm/eac"
cp "$HERE"/eac.h "$HERE"/eac-*.c "$HERE"/meson.build "$Q/hw/arm/eac/"
if ! grep -q "subdir('eac')" "$Q/hw/arm/meson.build"; then
  sed -i "s/^hw_arch += {'arm': arm_ss}/subdir('eac')\n&/" "$Q/hw/arm/meson.build"
fi
if ! grep -q "^config EAC" "$Q/hw/arm/Kconfig"; then
  cat >> "$Q/hw/arm/Kconfig" <<'KC'

config EAC
    bool
    default y
    depends on TCG && ARM
    select ARM_V7M
    select ARM_GIC
    select PL011
    select PTIMER
KC
fi
echo "eac runtime installed into $Q"
