"""Load, check and normalise a chip description (chip.yaml).

The YAML is what Claude writes from design documents or RTL; it is meant
to be read and corrected by people. `normalise()` turns it into the flat
form the emulator runtimes load (chip.emu.json).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

import yaml

from .roles import (CORES_A, CORES_M, KNOWN_IP_MODELS, MODELS, ROLES,
                    TRIGGER_ROLES, UART_MODELS)

ACC_RO = 1
ACC_WO = 2
FIELD_ACCESS = {"rw", "ro", "wo", "w1c", "trigger"}


class SpecError(Exception):
    pass


@dataclass
class Report:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)

    def ok(self):
        return not self.errors


def parse_int(v, what="value"):
    if isinstance(v, bool):
        raise SpecError(f"{what}: expected a number, got {v!r}")
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        s = v.strip().replace("_", "")
        m = re.fullmatch(r"(0x[0-9a-fA-F]+|\d+)\s*([KMG]i?B?)?", s, re.I)
        if m:
            n = int(m.group(1), 0)
            unit = (m.group(2) or "").upper()[:1]
            return n * {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30}[unit]
    raise SpecError(f"{what}: cannot parse {v!r} as a number/size")


def parse_bits(v, what):
    """'7:0' / '3' / 3 / [7,0] -> mask"""
    if isinstance(v, int):
        hi = lo = v
    elif isinstance(v, (list, tuple)) and len(v) == 2:
        hi, lo = int(v[0]), int(v[1])
    elif isinstance(v, str):
        m = re.fullmatch(r"\s*(\d+)\s*(?::\s*(\d+))?\s*", v)
        if not m:
            raise SpecError(f"{what}: bad bit range {v!r}")
        hi = int(m.group(1))
        lo = int(m.group(2)) if m.group(2) is not None else hi
    else:
        raise SpecError(f"{what}: bad bit range {v!r}")
    if hi < lo:
        hi, lo = lo, hi
    if hi > 31:
        raise SpecError(f"{what}: bit {hi} beyond 32-bit register")
    return ((1 << (hi - lo + 1)) - 1) << lo


def _load_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load(path) -> dict:
    """Load chip.yaml and merge `ip:` references (reusable IP block files)."""
    path = os.path.abspath(path)
    chip = _load_yaml(path)
    base_dir = os.path.dirname(path)
    periphs = []
    for p in chip.get("peripherals") or []:
        if "ip" in p:
            ip_path = os.path.join(base_dir, p["ip"])
            ip = _load_yaml(ip_path)
            merged = {k: v for k, v in ip.items() if k not in ("ip_name", "doc")}
            merged["ip_name"] = ip.get("ip_name") or os.path.splitext(
                os.path.basename(ip_path))[0]
            if ip.get("assumptions"):
                merged["assumptions"] = list(ip["assumptions"])
            for k, v in p.items():
                if k == "ip":
                    continue
                if k == "assumptions":
                    merged.setdefault("assumptions", []).extend(v)
                else:
                    merged[k] = v
            p = merged
        for rname, ov in (p.pop("overrides", None) or {}).items():
            regs = p.get("registers") or []
            hit = [r for r in regs if r.get("name") == rname]
            if not hit:
                raise SpecError(f"peripheral {p.get('name')}: override for unknown register {rname}")
            idx = regs.index(hit[0])
            regs = list(regs)
            regs[idx] = {**hit[0], **ov}
            p["registers"] = regs
        periphs.append(p)
    chip["peripherals"] = periphs
    chip["_path"] = path
    return chip


def _resolve_ref(ref, regs_by_name, where):
    """'REG' | 'REG.FIELD' | 'REG[7:0]' -> (reg_index, mask)"""
    m = re.fullmatch(r"\s*([A-Za-z_][\w]*)\s*(?:\.\s*([A-Za-z_]\w*)|\[([\d:\s]+)\])?\s*",
                     str(ref))
    if not m:
        raise SpecError(f"{where}: bad role reference {ref!r}")
    rname, fname, bits = m.groups()
    if rname not in regs_by_name:
        raise SpecError(f"{where}: register {rname!r} not found")
    idx, reg = regs_by_name[rname]
    if fname:
        for f in reg.get("fields") or []:
            if f["name"] == fname:
                return idx, parse_bits(f["bits"], f"{where} {rname}.{fname}")
        raise SpecError(f"{where}: field {rname}.{fname} not found")
    if bits:
        return idx, parse_bits(bits, where)
    width = reg.get("width", 32)
    return idx, (1 << width) - 1 if width < 32 else 0xFFFFFFFF


def _collect_assumed(node, where, out):
    a = node.get("assumed") if isinstance(node, dict) else None
    if a:
        out.append({"where": where, "note": a if isinstance(a, str) else "assumed"})


def normalise(chip: dict) -> tuple[dict, Report]:
    """Validate and flatten. Returns (emu_json_dict, report)."""
    rep = Report()
    out = {}
    try:
        info = chip.get("chip") or {}
        name = info.get("name")
        if not name or not re.fullmatch(r"[A-Za-z][\w-]*", name):
            rep.errors.append("chip.name is required (letters, digits, _ or -)")
            name = name or "chip"
        out["name"] = name
        _collect_assumed(info, "chip", rep.assumptions)

        cpu = chip.get("cpu") or {}
        core = str(cpu.get("core", "")).lower()
        if core in CORES_M:
            family = "m"
        elif core in CORES_A:
            family = "a"
        else:
            rep.errors.append(f"cpu.core {core!r} not supported; use one of "
                              f"{', '.join(CORES_M + CORES_A)}")
            family = "m"
        ocpu = {"core": core, "family": family,
                "count": int(cpu.get("count", 1)),
                "clock_hz": parse_int(cpu.get("clock_hz", 50_000_000), "cpu.clock_hz"),
                "reset_vector": parse_int(cpu.get("reset_vector", 0), "cpu.reset_vector")}
        _collect_assumed(cpu, "cpu", rep.assumptions)
        if family == "m":
            ocpu["nvic_irqs"] = int(cpu.get("nvic_irqs", 64))
            if ocpu["count"] != 1:
                rep.errors.append("Cortex-M: only one core per chip is supported")
        else:
            gic = cpu.get("gic") or {}
            if not gic:
                rep.errors.append("Cortex-A: cpu.gic {version, dist_base, cpu_base, num_spi} required")
            ocpu["gic"] = {"version": int(gic.get("version", 2)),
                           "dist_base": parse_int(gic.get("dist_base", 0), "gic.dist_base"),
                           "cpu_base": parse_int(gic.get("cpu_base", 0), "gic.cpu_base"),
                           "num_spi": int(gic.get("num_spi", 64))}
            if ocpu["gic"]["version"] != 2:
                rep.errors.append("only GICv2 is supported by this prototype (GICv3 is planned)")
            ocpu["el3"] = bool(cpu.get("el3", True))
            ocpu["el2"] = bool(cpu.get("el2", False))
            if "timer_hz" in cpu:
                ocpu["timer_hz"] = parse_int(cpu["timer_hz"], "cpu.timer_hz")
            if core in ("cortex-a7", "cortex-a9", "cortex-a15") and ocpu["reset_vector"] not in (0, 0xFFFF0000):
                rep.errors.append("32-bit Cortex-A cores reset to 0x0 or 0xFFFF0000 only")
        out["cpu"] = ocpu

        mems = []
        for i, m in enumerate(chip.get("memory") or []):
            kind = m.get("kind", "ram")
            if kind not in ("ram", "rom", "flash"):
                rep.errors.append(f"memory[{i}] {m.get('name')}: kind must be ram/rom/flash")
            mems.append({"name": m.get("name", f"MEM{i}"), "kind": kind,
                         "base": parse_int(m["base"], f"memory {m.get('name')}.base"),
                         "size": parse_int(m["size"], f"memory {m.get('name')}.size")})
            _collect_assumed(m, f"memory {m.get('name')}", rep.assumptions)
        if not mems:
            rep.errors.append("memory: at least one region is required")
        if not any(m["base"] <= ocpu["reset_vector"] < m["base"] + m["size"] and m["kind"] != "ram"
                   for m in mems):
            rep.warnings.append(f"reset_vector 0x{ocpu['reset_vector']:x} is not inside a flash/rom region")
        out["memory"] = mems

        periphs = []
        uart_index = 0
        for p in chip.get("peripherals") or []:
            op = _normalise_periph(p, family, ocpu, rep)
            if op is None:
                continue
            if op["model"] in UART_MODELS:
                op["uart_index"] = p.get("uart_index", uart_index)
                uart_index += 1
            periphs.append(op)
        out["peripherals"] = periphs

        _check_overlaps(mems, periphs, ocpu, rep)
    except SpecError as e:
        rep.errors.append(str(e))
    return out, rep


def _normalise_periph(p, family, cpu, rep):
    pname = p.get("name")
    where = f"peripheral {pname}"
    if not pname:
        rep.errors.append("peripheral without name")
        return None
    model = p.get("model", "generic")
    if model not in MODELS:
        rep.errors.append(f"{where}: unknown model {model!r} ({', '.join(MODELS)})")
        return None
    _collect_assumed(p, where, rep.assumptions)
    for a in p.get("assumptions") or []:
        rep.assumptions.append({"where": where, "note": a})
    op = {"name": pname, "model": model,
          "base": parse_int(p["base"], f"{where}.base"),
          "size": parse_int(p.get("size", 0x1000), f"{where}.size")}
    if p.get("ip_name"):
        op["ip"] = p["ip_name"]
    if "irq" in p and p["irq"] is not None:
        op["irq"] = int(p["irq"])
        if family == "m" and not (0 <= op["irq"] < cpu["nvic_irqs"]):
            rep.errors.append(f"{where}: irq {op['irq']} outside NVIC range 0..{cpu['nvic_irqs']-1}")
        if family == "a":
            n = cpu["gic"]["num_spi"]
            if not (32 <= op["irq"] < 32 + n):
                rep.errors.append(f"{where}: irq must be a GIC INTID in 32..{31+n} (SPI), got {op['irq']}")
    if model == "timer":
        op["clock_hz"] = parse_int(p.get("clock_hz", cpu["clock_hz"]), f"{where}.clock_hz")
        op["count_up"] = bool(p.get("count_up", False))
        op["periodic_default"] = bool(p.get("periodic_default", True))
        if "clock_hz" not in p:
            rep.assumptions.append({"where": where,
                                    "note": f"timer clock not given; using CPU clock {cpu['clock_hz']} Hz"})
    if model in KNOWN_IP_MODELS:
        return op

    regs_out, regs_by_name = [], {}
    for i, r in enumerate(p.get("registers") or []):
        rw = f"{where} register {r.get('name')}"
        if "name" not in r or "offset" not in r:
            rep.errors.append(f"{rw}: name and offset are required")
            continue
        off = parse_int(r["offset"], f"{rw}.offset")
        if off % 4:
            rep.errors.append(f"{rw}: offset 0x{off:x} not 32-bit aligned")
        if off >= op["size"]:
            rep.errors.append(f"{rw}: offset 0x{off:x} beyond block size 0x{op['size']:x}")
        acc = r.get("access", "rw")
        reset = parse_int(r.get("reset", 0), f"{rw}.reset")
        wmask = w1c = trig = 0
        flags = 0
        fields = r.get("fields") or []
        _collect_assumed(r, rw, rep.assumptions)
        if fields:
            used = 0
            for f in fields:
                fw = f"{rw}.{f.get('name')}"
                m = parse_bits(f["bits"], fw)
                if used & m:
                    rep.errors.append(f"{fw}: overlaps another field")
                used |= m
                fa = f.get("access", acc if acc in FIELD_ACCESS else "rw")
                if fa not in FIELD_ACCESS:
                    rep.errors.append(f"{fw}: access must be one of {sorted(FIELD_ACCESS)}")
                if fa in ("rw", "wo"):
                    wmask |= m
                elif fa == "w1c":
                    w1c |= m
                elif fa == "trigger":
                    trig |= m
                if "reset" in f:
                    fr = parse_int(f["reset"], f"{fw}.reset")
                    reset = (reset & ~m) | ((fr << ((m & -m).bit_length() - 1)) & m)
                _collect_assumed(f, fw, rep.assumptions)
            if acc == "ro" and not (wmask | w1c | trig):
                flags |= ACC_RO
            if acc == "wo":
                flags |= ACC_WO
        else:
            full = 0xFFFFFFFF
            if acc == "ro":
                flags |= ACC_RO
            elif acc == "wo":
                flags |= ACC_WO
                wmask = full
            elif acc == "w1c":
                w1c = full
            elif acc == "trigger":
                trig = full
            elif acc == "rw":
                wmask = full
            else:
                rep.errors.append(f"{rw}: access must be rw/ro/wo/w1c/trigger")
        regs_by_name[r["name"]] = (len(regs_out), r)
        regs_out.append({"name": r["name"], "offset": off, "reset": reset,
                         "wmask": wmask, "w1c": w1c, "trigger": trig,
                         "flags": flags})
    seen = {}
    for r in regs_out:
        if r["offset"] in seen:
            rep.errors.append(f"{where}: registers {seen[r['offset']]} and {r['name']} share offset 0x{r['offset']:x}")
        seen[r["offset"]] = r["name"]
    op["regs"] = regs_out

    bind = {}
    roles = p.get("roles") or {}
    for role, ref in roles.items():
        if role not in ROLES:
            rep.errors.append(f"{where}: unknown role {role!r}")
            continue
        try:
            idx, mask = _resolve_ref(ref, regs_by_name, f"{where} role {role}")
        except SpecError as e:
            rep.errors.append(str(e))
            continue
        bind[role] = [idx + 1, mask]
        if role in TRIGGER_ROLES and role not in ("set", "clr"):
            r = regs_out[idx]
            if not (r["trigger"] & mask):
                rep.warnings.append(f"{where}: role {role} -> {ref} should be access: trigger "
                                    "(write-1 action bit); treating it as one")
                r["trigger"] |= mask
                r["wmask"] &= ~mask
    req, rec, _ = MODELS[model]
    for role in req:
        if role not in bind:
            rep.errors.append(f"{where}: model {model} needs role {role!r}")
    for role in rec:
        if role not in bind:
            rep.warnings.append(f"{where}: model {model} works better with role {role!r}")
    op["bind"] = bind
    return op


def _check_overlaps(mems, periphs, cpu, rep):
    spans = [(m["base"], m["base"] + m["size"], f"memory {m['name']}") for m in mems]
    spans += [(p["base"], p["base"] + p["size"], f"peripheral {p['name']}") for p in periphs]
    if cpu["family"] == "a":
        g = cpu["gic"]
        spans += [(g["dist_base"], g["dist_base"] + 0x1000, "GIC distributor"),
                  (g["cpu_base"], g["cpu_base"] + 0x2000, "GIC CPU interface")]
    else:
        spans.append((0xE0000000, 0xE0100000, "Cortex-M private peripheral bus"))
    spans.sort()
    for a, b in zip(spans, spans[1:]):
        if b[0] < a[1]:
            rep.errors.append(f"address overlap: {a[2]} [0x{a[0]:x}-0x{a[1]-1:x}] and "
                              f"{b[2]} [0x{b[0]:x}-0x{b[1]-1:x}]")
    irqs = {}
    for p in periphs:
        if "irq" in p:
            if p["irq"] in irqs:
                rep.warnings.append(f"IRQ {p['irq']} shared by {irqs[p['irq']]} and {p['name']}")
            irqs[p["irq"]] = p["name"]


def write_emu_json(emu: dict, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(emu, f, indent=1)
