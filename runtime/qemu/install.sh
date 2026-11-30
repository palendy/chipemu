#!/bin/sh
# Install the chipemu runtime into a QEMU source tree (tested with 8.2.x).
# Usage: install.sh <qemu-src-dir>
set -eu
Q=${1:?usage: install.sh <qemu-src-dir>}
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$Q/hw/arm/chipemu"
cp "$HERE"/chipemu.h "$HERE"/chipemu-*.c "$HERE"/meson.build "$Q/hw/arm/chipemu/"
if ! grep -q "subdir('chipemu')" "$Q/hw/arm/meson.build"; then
  sed -i "s/^hw_arch += {'arm': arm_ss}/subdir('chipemu')\n&/" "$Q/hw/arm/meson.build"
fi
if ! grep -q "^config CHIPEMU" "$Q/hw/arm/Kconfig"; then
  cat >> "$Q/hw/arm/Kconfig" <<'KC'

config CHIPEMU
    bool
    default y
    depends on TCG && ARM
    select ARM_V7M
    select ARM_GIC
    select PL011
    select PTIMER
KC
fi
echo "chipemu runtime installed into $Q"
