"""Build a flash image from firmware (.elf / .hex / .bin) -- the 'download' step.

The image has the size of the chip's boot flash, erased to 0xFF, with every
loadable ELF segment placed at its load address (LMA).
"""
from __future__ import annotations

import struct


def boot_flash(emu):
    rv = emu["cpu"]["reset_vector"]
    for m in emu["memory"]:
        if m["kind"] in ("flash", "rom") and m["base"] <= rv < m["base"] + m["size"]:
            return m
    for m in emu["memory"]:
        if m["kind"] == "flash":
            return m
    raise ValueError("chip has no flash/rom region to download into")


def _elf_segments(data):
    if data[:4] != b"\x7fELF":
        raise ValueError("not an ELF file")
    is64 = data[4] == 2
    if data[5] != 1:
        raise ValueError("only little-endian ELF supported")
    if is64:
        phoff, = struct.unpack_from("<Q", data, 0x20)
        phentsize, phnum = struct.unpack_from("<HH", data, 0x36)
    else:
        phoff, = struct.unpack_from("<I", data, 0x1C)
        phentsize, phnum = struct.unpack_from("<HH", data, 0x2A)
    for i in range(phnum):
        o = phoff + i * phentsize
        if is64:
            ptype, _, off, _, paddr, filesz, _, _ = struct.unpack_from("<IIQQQQQQ", data, o)
        else:
            ptype, off, _, paddr, filesz, _, _, _ = struct.unpack_from("<IIIIIIII", data, o)
        if ptype == 1 and filesz:
            yield paddr, data[off:off + filesz]


def _hex_records(text):
    upper = 0
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln.startswith(":"):
            continue
        b = bytes.fromhex(ln[1:])
        n, addr, typ = b[0], (b[1] << 8) | b[2], b[3]
        payload = b[4:4 + n]
        if typ == 0:
            yield upper + addr, payload
        elif typ == 2:
            upper = int.from_bytes(payload, "big") << 4
        elif typ == 4:
            upper = int.from_bytes(payload, "big") << 16
        elif typ == 1:
            break


def build(emu, firmware, out_path, bin_offset=0):
    fl = boot_flash(emu)
    img = bytearray(b"\xff" * fl["size"])
    raw = open(firmware, "rb").read()
    if raw[:4] == b"\x7fELF":
        chunks = list(_elf_segments(raw))
    elif firmware.lower().endswith((".hex", ".ihex")):
        chunks = list(_hex_records(raw.decode("ascii", "replace")))
    else:
        chunks = [(fl["base"] + bin_offset, raw)]
    placed, skipped = 0, []
    for addr, blob in chunks:
        off = addr - fl["base"]
        if 0 <= off and off + len(blob) <= fl["size"]:
            img[off:off + len(blob)] = blob
            placed += len(blob)
        else:
            skipped.append((addr, len(blob)))
    with open(out_path, "wb") as f:
        f.write(img)
    return fl, placed, skipped


def producer(path):
    """Which toolchain built this ELF, from its .comment section: 'gcc', 'armclang'
    (Arm Compiler 6, or the ac6check stand-in built on clang), 'armcc' (Arm Compiler 5)
    or None when it cannot tell."""
    data = open(path, "rb").read()
    if data[:4] != b"\x7fELF" or data[4] != 1 and data[4] != 2:
        return None
    is64 = data[4] == 2
    try:
        if is64:
            shoff, = struct.unpack_from("<Q", data, 0x28)
            shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3A)
        else:
            shoff, = struct.unpack_from("<I", data, 0x20)
            shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x2E)

        def sh(i):
            o = shoff + i * shentsize
            if is64:
                name, _, _, _, off, size = struct.unpack_from("<IIQQQQ", data, o)
            else:
                name, _, _, _, off, size = struct.unpack_from("<IIIIII", data, o)
            return name, off, size
        _, stroff, _ = sh(shstrndx)
        comment = b""
        for i in range(shnum):
            name, off, size = sh(i)
            if data[stroff + name:stroff + name + 9] == b".comment\x00":
                comment = data[off:off + size]
    except struct.error:
        return None
    if b"ARM C/C++ Compiler" in comment or b"armcc" in comment:
        return "armcc"
    if b"armclang" in comment or b"armlink" in comment or b"Arm Compiler" in comment \
            or b"clang version" in comment:
        return "armclang"
    if b"GCC:" in comment:
        return "gcc"
    return None
