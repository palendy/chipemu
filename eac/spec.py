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

from .roles import (CORES_A, CORES_M, INVERTIBLE_ROLES, KNOWN_IP_MODELS, MODELS, ROLES,
                    TRIGGER_ROLES, UART_MODELS)

ACC_RO = 1
ACC_WO = 2
FIELD_ACCESS = {"rw", "ro", "wo", "w1c", "w0c", "trigger"}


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


def _svd_peripherals(chip, base_dir):
    """`svd: file.svd` in chip.yaml: every SVD peripheral becomes a generic
    register file; entries under `peripherals:` with the same name are
    layered on top (model, roles, irq, overrides)."""
    from . import importers
    svd_path = os.path.join(base_dir, chip["svd"])
    if not os.path.exists(svd_path):
        raise SpecError(f"svd: {svd_path} not found")
    dev = importers.parse_svd(svd_path)
    overlay = {p.get("name"): p for p in chip.get("peripherals") or []}
    unknown = [n for n in overlay if n not in {d["name"] for d in dev["peripherals"]}]
    out = []
    for d in dev["peripherals"]:
        p = {"name": d["name"], "ip_name": d["ip_name"], "base": d["base"],
             "size": d["size"], "registers": d["registers"], "source": d["source"]}
        if d["name"] in overlay:
            p.update({k: v for k, v in overlay[d["name"]].items() if k != "name"})
        out.append(p)
    # peripherals the SVD does not have are added as written
    out += [overlay[n] for n in unknown]
    chip.setdefault("_svd", {"device": dev["device"], "cpu": dev["cpu"],
                             "skipped": dev["skipped"], "path": chip["svd"]})
    return out


def _apply_override(regs, rname, ov, where):
    hit = [r for r in regs if r.get("name") == rname]
    if not hit:
        raise SpecError(f"{where}: override for unknown register {rname}")
    idx = regs.index(hit[0])
    new = {**hit[0], **{k: v for k, v in ov.items() if k != "fields"}}
    fov = ov.get("fields")
    if isinstance(fov, dict):                     # merge fields by name
        fields = [dict(f) for f in hit[0].get("fields") or []]
        names = [f["name"] for f in fields]
        for fname, fo in fov.items():
            if fname in names:
                fields[names.index(fname)].update(fo)
            else:
                fields.append({"name": fname, **fo})
        new["fields"] = fields
    elif fov is not None:
        new["fields"] = fov
    regs = list(regs)
    regs[idx] = new
    return regs


def load(path) -> dict:
    """Load chip.yaml and merge `ip:` references (reusable IP block files)
    and, if given, the peripherals of a CMSIS-SVD file (`svd:`)."""
    path = os.path.abspath(path)
    chip = _load_yaml(path)
    base_dir = os.path.dirname(path)
    periphs = []
    src_list = (_svd_peripherals(chip, base_dir) if chip.get("svd")
                else chip.get("peripherals") or [])
    for p in src_list:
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
        p = dict(p)
        for rname, ov in (p.pop("overrides", None) or {}).items():
            p["registers"] = _apply_override(p.get("registers") or [], rname, ov,
                                             f"peripheral {p.get('name')}")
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
            ocpu["bitband"] = bool(cpu.get("bitband", False))
            if ocpu["bitband"] and core not in ("cortex-m3", "cortex-m4"):
                rep.errors.append("cpu.bitband: only Cortex-M3/M4 have the bit-band regions")
            if ocpu["count"] != 1:
                rep.errors.append("Cortex-M: only one core per chip is supported")
            # NVIC priority bits and MPU: chip.yaml, else the SVD <cpu>, else the core's maximum
            svd_cpu = (chip.get("_svd") or {}).get("cpu") or {}
            v6m = core in ("cortex-m0",)
            pb = cpu.get("nvic_prio_bits", svd_cpu.get("nvic_prio_bits") or None)
            if pb is None:
                pb = 2 if v6m else 8
                rep.assumptions.append({"where": "cpu.nvic_prio_bits",
                                        "note": f"not given; using {pb} (the core's maximum). "
                                                "Most chips implement 3 or 4: set it from the TRM/RTL"})
            pb = int(pb)
            if not (2 <= pb <= 8) or (v6m and pb != 2):
                rep.errors.append(f"cpu.nvic_prio_bits {pb}: must be 2..8 (Cortex-M0: 2)")
            ocpu["nvic_prio_bits"] = pb
            mpu = cpu.get("mpu", svd_cpu.get("mpu") if "mpu" in svd_cpu else None)
            if "mpu_regions" in cpu:
                ocpu["mpu_regions"] = int(cpu["mpu_regions"])
            elif mpu is False:
                ocpu["mpu_regions"] = 0
            elif isinstance(mpu, int) and not isinstance(mpu, bool):
                ocpu["mpu_regions"] = mpu
            if ocpu.get("mpu_regions") not in (None, 0, 8, 16) or (v6m and ocpu.get("mpu_regions")):
                rep.errors.append(f"cpu.mpu_regions {ocpu['mpu_regions']}: use 0 (no MPU), 8 or 16"
                                  + (" (Cortex-M0 has none)" if v6m else ""))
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
            if kind not in ("ram", "rom", "flash", "alias", "raz"):
                rep.errors.append(f"memory[{i}] {m.get('name')}: kind must be ram/rom/flash/alias/raz")
            om = {"name": m.get("name", f"MEM{i}"), "kind": kind,
                  "base": parse_int(m["base"], f"memory {m.get('name')}.base")}
            if kind == "alias":
                tgt = [x for x in mems if x["name"] == m.get("of") and x["kind"] != "alias"]
                if not tgt:
                    rep.errors.append(f"memory {om['name']}: alias needs `of:` naming a region listed above it")
                    continue
                om["of"] = m["of"]
                om["size"] = parse_int(m.get("size", tgt[0]["size"]), f"memory {om['name']}.size")
            else:
                om["size"] = parse_int(m["size"], f"memory {m.get('name')}.size")
            mems.append(om)
            _collect_assumed(m, f"memory {m.get('name')}", rep.assumptions)
        if not mems:
            rep.errors.append("memory: at least one region is required")
        if not any(m["base"] <= ocpu["reset_vector"] < m["base"] + m["size"]
                   and m["kind"] in ("rom", "flash") for m in mems):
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
            if p.get("clock_gate"):
                op["_gate"] = p["clock_gate"]
            periphs.append(op)
        _resolve_gates(chip, periphs, rep)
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
    if p.get("source"):
        op["source"] = p["source"]
    if "irq" in p and p["irq"] is not None:
        irqs = p["irq"] if isinstance(p["irq"], list) else [p["irq"]]
        irqs = [int(i) for i in irqs]
        if len(irqs) > 1 and model != "host":
            rep.errors.append(f"{where}: only model: host can drive several interrupt lines")
        if len(irqs) > 16:
            rep.errors.append(f"{where}: at most 16 interrupt lines")
        for irq in irqs:
            if family == "m" and not (0 <= irq < cpu["nvic_irqs"]):
                rep.errors.append(f"{where}: irq {irq} outside NVIC range 0..{cpu['nvic_irqs']-1}")
            if family == "a":
                n = cpu["gic"]["num_spi"]
                if not (32 <= irq < 32 + n):
                    rep.errors.append(f"{where}: irq must be a GIC INTID in 32..{31+n} (SPI), got {irq}")
        if isinstance(p["irq"], list):
            op["irqs"] = irqs
        else:
            op["irq"] = irqs[0]
    if model == "host":
        hm = p.get("host_model")
        if not hm:
            rep.errors.append(f"{where}: model host needs host_model: <name> "
                              "(a class in eac.host.models or module:Class)")
        op["host_model"] = hm
        if p.get("host_params"):
            op["host_params"] = p["host_params"]
    if model == "timer":
        op["clock_hz"] = parse_int(p.get("clock_hz", cpu["clock_hz"]), f"{where}.clock_hz")
        op["count_up"] = bool(p.get("count_up", False))
        op["periodic_default"] = bool(p.get("periodic_default", True))
        if p.get("oneshot_clears_enable"):
            op["oneshot_clears_enable"] = True
    if model == "i2c" and p.get("address_in_tx"):
        op["address_in_tx"] = True
    if model == "i2c" and p.get("read_sets_nack"):
        # OpenCores i2c: after RD, SR.RXACK shows the ACK bit the master sent (CR.ACK)
        op["read_sets_nack"] = True
    if model == "i2c" and p.get("stop_clears_nack"):
        # e.g. OpenCores i2c with slave mode: any START/STOP on the bus resets
        # the byte controller, so SR.RXACK reads 0 after a STOP
        op["stop_clears_nack"] = True
    if model == "ns16550":
        shift = int(p.get("reg_shift", 0))
        if shift not in (0, 2):
            rep.errors.append(f"{where}: reg_shift must be 0 (byte registers) or 2 (word stride)")
        op["reg_shift"] = shift
        if not p.get("registers"):
            p = dict(p, registers=ns16550_registers(shift))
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
        wmask = w1c = w0c = trig = 0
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
                elif fa == "w0c":
                    w0c |= m
                elif fa == "trigger":
                    trig |= m
                if "reset" in f:
                    fr = parse_int(f["reset"], f"{fw}.reset")
                    reset = (reset & ~m) | ((fr << ((m & -m).bit_length() - 1)) & m)
                _collect_assumed(f, fw, rep.assumptions)
            if acc == "ro" and not (wmask | w1c | w0c | trig):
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
            elif acc == "w0c":
                w0c = full
            elif acc == "trigger":
                trig = full
            elif acc == "rw":
                wmask = full
            else:
                rep.errors.append(f"{rw}: access must be rw/ro/wo/w1c/w0c/trigger")
        if r["name"] in regs_by_name:
            rep.errors.append(f"{rw}: register name used twice")
        regs_by_name[r["name"]] = (len(regs_out), r)
        regs_out.append({"name": r["name"], "offset": off, "reset": reset,
                         "wmask": wmask, "w1c": w1c, "w0c": w0c, "trigger": trig,
                         "flags": flags})
    # banked registers: visible only while a one-bit field has a given value
    for name, (idx, r) in regs_by_name.items():
        if "bank" not in r:
            continue
        ref = str(r["bank"]).strip()
        want = 0 if ref.startswith("!") else 1
        try:
            bi, bm = _resolve_ref(ref.lstrip("!"), regs_by_name, f"{where} register {name} bank")
        except SpecError as e:
            rep.errors.append(str(e))
            continue
        if bin(bm).count("1") != 1:
            rep.errors.append(f"{where} register {name}: bank must be a one-bit field ({ref})")
            continue
        regs_out[idx]["bank"] = [bi + 1, bm, want]
    # several registers may share an offset when they never answer the same
    # access: a read-only/write-only pair (RBR/THR) or exclusive banks (DLL/THR)
    for i, a in enumerate(regs_out):
        for b in regs_out[i + 1:]:
            if a["offset"] != b["offset"]:
                continue
            ba, bb = a.get("bank"), b.get("bank")
            exclusive = ba and bb and ba[:2] == bb[:2] and ba[2] != bb[2]
            ra, rb = not a["flags"] & ACC_WO, not b["flags"] & ACC_WO
            wa, wb = not a["flags"] & ACC_RO, not b["flags"] & ACC_RO
            split = ba == bb and not (ra and rb) and not (wa and wb)
            if not (exclusive or split):
                rep.errors.append(
                    f"{where}: registers {a['name']} and {b['name']} share offset 0x{a['offset']:x}; "
                    "allowed only for a read-only + write-only pair or registers in exclusive "
                    "banks (bank: FIELD / bank: !FIELD)")
    op["regs"] = regs_out

    bind = {}
    roles = p.get("roles") or {}
    for role, ref in roles.items():
        if role not in ROLES:
            rep.errors.append(f"{where}: unknown role {role!r}")
            continue
        inv = isinstance(ref, str) and ref.lstrip().startswith("!")
        if inv:
            ref = ref.lstrip()[1:]
        try:
            idx, mask = _resolve_ref(ref, regs_by_name, f"{where} role {role}")
        except SpecError as e:
            rep.errors.append(str(e))
            continue
        if inv:
            if role not in INVERTIBLE_ROLES:
                rep.errors.append(f"{where}: role {role} cannot be inverted (only "
                                  f"{', '.join(sorted(INVERTIBLE_ROLES))})")
                continue
            if bin(mask).count("1") != 1:
                rep.errors.append(f"{where}: inverted role {role} -> !{ref} must be a one-bit field")
                continue
        bind[role] = [idx + 1, mask, 1] if inv else [idx + 1, mask]
        if role in TRIGGER_ROLES and role not in ("set", "clr"):
            r = regs_out[idx]
            if not (r["trigger"] & mask):
                rep.warnings.append(f"{where}: role {role} -> {ref} should be access: trigger "
                                    "(write-1 action bit); treating it as one")
                r["trigger"] |= mask
                r["wmask"] &= ~mask
    mirrors = []
    for dst, src in (p.get("mirrors") or {}).items():
        # "SRC" or "SRC & ENABLE" (masked status: MIS = RIS & IE)
        parts = [s.strip() for s in str(src).split("&")]
        try:
            di, dm = _resolve_ref(dst, regs_by_name, f"{where} mirror {dst}")
            si, sm = _resolve_ref(parts[0], regs_by_name, f"{where} mirror {src}")
            extra = []
            if len(parts) == 2:
                ai, am = _resolve_ref(parts[1], regs_by_name, f"{where} mirror {src}")
                if bin(am).count("1") != 1:
                    raise SpecError(f"{where}: mirror {dst} <- {src}: the AND term must be one bit")
                extra = [ai + 1, am]
            elif len(parts) > 2:
                raise SpecError(f"{where}: mirror {dst} <- {src}: at most one '&'")
        except SpecError as e:
            rep.errors.append(str(e))
            continue
        if bin(dm).count("1") != bin(sm).count("1"):
            rep.errors.append(f"{where}: mirror {dst} <- {src}: fields differ in width")
        mirrors.append([di + 1, dm, si + 1, sm] + extra)
    if mirrors:
        op["mirrors"] = mirrors
    clears = []
    for src, dst in (p.get("clears") or {}).items():
        # "REG.FIELD": writing 1 there clears dst; "REG": any write clears dst
        try:
            si, sm = _resolve_ref(src, regs_by_name, f"{where} clears {src}")
            di, dm = _resolve_ref(dst, regs_by_name, f"{where} clears {src}")
        except SpecError as e:
            rep.errors.append(str(e))
            continue
        any_write = "." not in str(src) and "[" not in str(src)
        clears.append([si + 1, sm, di + 1, dm, int(any_write)])
    if clears:
        op["clears"] = clears
    # chip-level software reset from a register write, and what survives a system reset
    if p.get("system_reset"):
        ref = str(p["system_reset"])
        try:
            si, sm = _resolve_ref(ref, regs_by_name, f"{where} system_reset")
            entry = [si + 1, sm]
            if p.get("system_reset_key") is not None:
                entry.append(parse_int(p["system_reset_key"], f"{where}.system_reset_key"))
            op["sysreset"] = entry
            if p.get("reset_cause"):
                ci, cm = _resolve_ref(p["reset_cause"], regs_by_name, f"{where} reset_cause")
                op["reset_cause"] = [ci + 1, cm]
        except SpecError as e:
            rep.errors.append(str(e))
    elif p.get("reset_cause") or p.get("system_reset_key") is not None:
        rep.errors.append(f"{where}: reset_cause / system_reset_key need system_reset")
    for name in p.get("keep_on_reset") or []:
        if name not in regs_by_name:
            rep.errors.append(f"{where}: keep_on_reset: no register {name}")
            continue
        regs_out[regs_by_name[name][0]]["flags"] |= 4   # CE_KEEP: power-on reset only
    srcs = []
    for pair in p.get("irq_sources") or []:
        try:
            fi, fm = _resolve_ref(pair[0], regs_by_name, f"{where} irq_sources")
            ei, em = _resolve_ref(pair[1], regs_by_name, f"{where} irq_sources")
        except (SpecError, IndexError, TypeError) as e:
            rep.errors.append(f"{where}: irq_sources entries are [flag, enable]: {e}")
            continue
        srcs.append([fi + 1, fm, ei + 1, em])
    if srcs:
        op["irq_sources"] = srcs
    req, rec, _ = MODELS[model]
    if model == "i2c" and op.get("address_in_tx"):
        req = tuple(r for r in req if r != "addr")     # the address is the first TX byte
    if model == "i2c" and op.get("read_sets_nack"):
        req = tuple(req) + ("send_nack", "nack")
    for role in req:
        if role not in bind:
            rep.errors.append(f"{where}: model {model} needs role {role!r}")
    for role in rec:
        if role not in bind:
            rep.warnings.append(f"{where}: model {model} works better with role {role!r}")
    op["bind"] = bind
    return op


def _resolve_gates(chip, periphs, rep):
    """clock_gate: "SYSCTRL.CLKRDY.UART0" -> {"p": "SYSCTRL", "reg1": n, "mask": m}.
    While the bit is 0 the block ignores writes and reads as 0 (clock off)."""
    by_name = {p["name"]: p for p in periphs}
    for p in periphs:
        ref = p.pop("_gate", None)
        if not ref:
            continue
        where = f"peripheral {p['name']} clock_gate"
        other, _, rest = str(ref).partition(".")
        o = by_name.get(other)
        if o is None or not rest:
            rep.errors.append(f"{where}: {ref!r} must be PERIPHERAL.REG.FIELD or PERIPHERAL.REG[n]")
            continue
        if o["model"] in ("host",) or "regs" not in o:
            rep.errors.append(f"{where}: {other} has no register table to read")
            continue
        regs_by_name = {r["name"]: (i, r) for i, r in enumerate(_raw_regs(chip, other))}
        try:
            idx, mask = _resolve_ref(rest, regs_by_name, where)
        except SpecError as e:
            rep.errors.append(str(e))
            continue
        if bin(mask).count("1") != 1:
            rep.errors.append(f"{where}: {ref} must be one bit")
            continue
        p["gate"] = {"p": other, "reg1": idx + 1, "mask": mask}


def _raw_regs(chip, name):
    for p in chip.get("peripherals") or []:
        if p.get("name") == name:
            return p.get("registers") or []
    return []


def ns16550_registers(shift):
    """Standard 16550 register file at stride 1 << shift (reset values of the
    PC16550D / OpenCores uart16550). DLAB banks DLL/DLM over RBR/THR/IER."""
    o = lambda n: n << shift
    lcr = "LCR.DLAB"
    return [
        {"name": "RBR", "offset": o(0), "access": "ro", "bank": "!" + lcr,
         "doc": "receive buffer (pops the RX FIFO)"},
        {"name": "THR", "offset": o(0), "access": "wo", "bank": "!" + lcr, "doc": "transmit holding"},
        {"name": "DLL", "offset": o(0), "access": "rw", "bank": lcr, "doc": "divisor latch low"},
        {"name": "IER", "offset": o(1), "access": "rw", "bank": "!" + lcr,
         "fields": [{"name": "ERBFI", "bits": 0}, {"name": "ETBEI", "bits": 1},
                    {"name": "ELSI", "bits": 2}, {"name": "EDSSI", "bits": 3}]},
        {"name": "DLM", "offset": o(1), "access": "rw", "bank": lcr, "doc": "divisor latch high"},
        {"name": "IIR", "offset": o(2), "access": "ro", "reset": 0xC1,
         "fields": [{"name": "NINT", "bits": 0}, {"name": "IID", "bits": "3:1"},
                    {"name": "FIFOEN", "bits": "7:6"}]},
        {"name": "FCR", "offset": o(2), "access": "wo",
         "fields": [{"name": "FIFOE", "bits": 0}, {"name": "RFIFOR", "bits": 1},
                    {"name": "XFIFOR", "bits": 2}, {"name": "RT", "bits": "7:6"}]},
        {"name": "LCR", "offset": o(3), "access": "rw", "reset": 0x03,
         "fields": [{"name": "WLS", "bits": "1:0"}, {"name": "STB", "bits": 2},
                    {"name": "PEN", "bits": 3}, {"name": "EPS", "bits": 4},
                    {"name": "SP", "bits": 5}, {"name": "BC", "bits": 6},
                    {"name": "DLAB", "bits": 7}]},
        {"name": "MCR", "offset": o(4), "access": "rw",
         "fields": [{"name": "DTR", "bits": 0}, {"name": "RTS", "bits": 1},
                    {"name": "OUT1", "bits": 2}, {"name": "OUT2", "bits": 3},
                    {"name": "LOOP", "bits": 4}]},
        {"name": "LSR", "offset": o(5), "access": "ro", "reset": 0x60,
         "fields": [{"name": "DR", "bits": 0}, {"name": "OE", "bits": 1},
                    {"name": "PE", "bits": 2}, {"name": "FE", "bits": 3},
                    {"name": "BI", "bits": 4}, {"name": "THRE", "bits": 5},
                    {"name": "TEMT", "bits": 6}, {"name": "RXFE", "bits": 7}]},
        {"name": "MSR", "offset": o(6), "access": "ro"},
        {"name": "SCR", "offset": o(7), "access": "rw"},
    ]


def _check_overlaps(mems, periphs, cpu, rep):
    # raz windows are background: memories and peripherals inside them take precedence
    spans = [(m["base"], m["base"] + m["size"], f"memory {m['name']}") for m in mems if m["kind"] != "raz"]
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
