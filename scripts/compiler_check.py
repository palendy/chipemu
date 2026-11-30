#!/usr/bin/env python3
"""Check EAC's Arm Compiler build path with a real, licensed armclang / armcc.

    python scripts/compiler_check.py --toolchain armclang --toolchain-path "C:/Program Files/ArmCompilerforEmbedded6.22/bin"
    python scripts/compiler_check.py --toolchain armcc    --toolchain-path C:/Keil_v5/ARM/ARMCC/bin

For each example it runs `eac build --toolchain ...` and `eac test` (QEMU), the same
steps CI runs with the ac6check stand-in, and writes compiler-check.txt with the
compiler version and every result. Send that file back if anything fails.
Run it from a clone of this repository after `pip install -e .` and `eac doctor`.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECTS = {
    # (dir, which toolchains apply)
    "examples/firmware/demo_m4": ("armclang", "armcc"),
    "examples/firmware/demo_a53": ("armclang",),
    "examples/acceptance/rs3100/firmware/bringup": ("armclang", "armcc"),
}
NEWFW = {"examples/acceptance/rs3100/chip.yaml": ("armclang", "armcc"),
         "examples/chips/demo_a53/chip.yaml": ("armclang",),
         "examples/acceptance/nx2200/chip.yaml": ("armclang",)}   # Cortex-M33: armcc cannot


def sh(cmd, cwd, log):
    log.write(f"\n$ {' '.join(cmd)}   (in {cwd})\n")
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    log.write(r.stdout + r.stderr)
    return r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--toolchain", choices=["armclang", "armcc"], required=True)
    ap.add_argument("--toolchain-path", default="")
    ap.add_argument("--backend", default="qemu")
    a = ap.parse_args()
    eac = shutil.which("eac") or sys.exit("eac not on PATH: pip install -e . first")
    tc = ["--toolchain", a.toolchain] + (["--toolchain-path", a.toolchain_path] if a.toolchain_path else [])
    out = os.path.join(os.getcwd(), "compiler-check.txt")
    results = []
    with open(out, "w", encoding="utf-8") as log:
        comp = os.path.join(a.toolchain_path, a.toolchain) if a.toolchain_path else a.toolchain
        for v in (["--version"], ["--vsn"]):
            r = subprocess.run([comp] + v, capture_output=True, text=True)
            if r.returncode == 0:
                log.write(r.stdout + r.stderr)
                print((r.stdout + r.stderr).strip().splitlines()[0])
                break
        work = tempfile.mkdtemp(prefix="eac-compiler-check-")
        jobs = [(os.path.join(ROOT, d), d) for d, t in PROJECTS.items() if a.toolchain in t]
        for chip, t in NEWFW.items():
            if a.toolchain in t:
                dst = os.path.join(work, os.path.basename(os.path.dirname(chip)))
                sh([eac, "new-fw", os.path.join(ROOT, chip), "-o", dst], ROOT, log)
                jobs.append((dst, f"new-fw {chip}"))
        for d, label in jobs:
            ok, last = sh([eac, "build"] + tc, d, log)
            if ok:
                ok, last = sh([eac, "test", "--backend", a.backend], d, log)
            results.append((ok, label, last[0]))
            print(f"{'ok  ' if ok else 'FAIL'}  {label}: {last[0]}")
            if os.path.isdir(os.path.join(ROOT, "examples")) and d.startswith(ROOT):
                sh([eac, "build", "--toolchain", "gcc"], d, log)   # leave the tree as it was
        log.write("\nSUMMARY\n" + "\n".join(f"{'ok' if ok else 'FAIL'}  {l}: {m}" for ok, l, m in results) + "\n")
    print(f"{sum(ok for ok, *_ in results)}/{len(results)} passed; details in {out}")
    return 0 if all(ok for ok, *_ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
