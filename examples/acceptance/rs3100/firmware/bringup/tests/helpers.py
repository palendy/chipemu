"""Shared helpers for the RS3100 bring-up tests."""
import os
import re

from eac.host import Emulator

CLK_HZ = 50_000_000     # rtl/rs3100_top.v:3-4,30: one 50 MHz clock for CPU, bus and peripherals


def boot(project, devs=None, **kw):
    return Emulator(project.chip, firmware=project.p("firmware"),
                    devices=project.devices() if devs is None else devs,
                    build_dir=project.build_dir, **kw)


def trace_lines(emu):
    return [ln for ln in emu.stderr_lines if ln.startswith("[eac]")]


def writes(trace, periph, reg):
    """Values written to PERIPH.REG, in order, with their trace line index."""
    rx = re.compile(rf"\[eac\] {periph} W {reg}\s+<- 0x([0-9a-f]+)")
    return [(i, int(m.group(1), 16)) for i, ln in enumerate(trace) if (m := rx.match(ln))]


def reads(trace, periph, reg):
    rx = re.compile(rf"\[eac\] {periph} R {reg}\s+= 0x([0-9a-f]+)")
    return [(i, int(m.group(1), 16)) for i, ln in enumerate(trace) if (m := rx.match(ln))]


def save_evidence(project, name, lines):
    path = os.path.join(project.dir, "evidence", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return path
