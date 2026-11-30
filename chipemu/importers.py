"""Turn machine-readable design sources into chipemu IP YAML skeletons.

- CMSIS-SVD (the register description every Cortex-M vendor ships):
  all peripherals of a device, with base, size, interrupts, registers,
  fields, access, reset values and derivedFrom sharing.
- IP-XACT (IEEE 1685 component XML): registers, fields, access, resets.
- RTL scan (Verilog/SystemVerilog): candidate register offsets from
  localparam/`define names and address-decode case items. This is a
  starting point for Claude/the engineer, never a complete model.
Behaviour (model + roles) is added afterwards; see the skill reference.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import yaml

ACCESS_MAP = {
    "read-write": "rw", "read-only": "ro", "write-only": "wo",
    "writeonce": "rw", "read-writeonce": "rw",
}


def _int(text, default=0):
    if text is None:
        return default
    t = text.strip().replace("_", "")
    m = re.fullmatch(r"(\d+)?'([hHdDbBoO])([0-9a-fA-F]+)", t)
    if m:
        return int(m.group(3), {"h": 16, "d": 10, "b": 2, "o": 8}[m.group(2).lower()])
    if not t:
        return default
    if t.startswith("#"):                      # SVD binary: #0101
        return int(t[1:].replace("x", "0"), 2)
    if t.isdigit():                            # SVD: no prefix means decimal
        return int(t, 10)
    return int(t, 0)


def _strip_ns(root):
    for el in root.iter():
        if "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def import_ipxact(path):
    root = _strip_ns(ET.parse(path).getroot())
    blocks = []
    for ab in root.iter("addressBlock"):
        regs = []
        for r in ab.iter("register"):
            reg = {"name": r.findtext("name"), "offset": f"0x{_int(r.findtext('addressOffset')):02X}"}
            acc = (r.findtext("access") or "").lower()
            if acc in ACCESS_MAP:
                reg["access"] = ACCESS_MAP[acc]
            rv = r.find("reset/value")
            if rv is None:
                rv = r.find("resets/reset/value")
            if rv is not None:
                reg["reset"] = f"0x{_int(rv.text):X}"
            desc = (r.findtext("description") or "").strip()
            if desc:
                reg["doc"] = " ".join(desc.split())
            fields = []
            for f in r.findall("field"):
                off = _int(f.findtext("bitOffset"))
                w = _int(f.findtext("bitWidth"), 1)
                fd = {"name": f.findtext("name"),
                      "bits": f"{off + w - 1}:{off}" if w > 1 else off}
                fa = (f.findtext("access") or acc or "").lower()
                mwv = (f.findtext("modifiedWriteValue") or "").lower()
                if mwv == "onetoclear":
                    fd["access"] = "w1c"
                elif mwv in ("onetoset",) and fa == "write-only":
                    fd["access"] = "trigger"
                elif fa in ACCESS_MAP:
                    fd["access"] = ACCESS_MAP[fa]
                frv = f.find("resets/reset/value")
                if frv is not None:
                    fd["reset"] = _int(frv.text)
                fdesc = (f.findtext("description") or "").strip()
                if fdesc:
                    fd["doc"] = " ".join(fdesc.split())
                fields.append(fd)
            if fields:
                reg["fields"] = fields
            regs.append(reg)
        blocks.append({
            "ip_name": (root.findtext("name") or "IP").upper(),
            "doc": f"imported from IP-XACT {path} (addressBlock {ab.findtext('name')})",
            "model": "generic",
            "size": f"0x{_int(ab.findtext('range'), 0x1000):X}",
            "registers": regs,
            "roles": {},
            "assumptions": ["imported as model: generic; choose a behaviour model and roles"],
        })
    return blocks


# ---------------------------------------------------------------- CMSIS-SVD
SVD_FIELD_ACCESS = {"read-only": "ro", "write-only": "wo", "read-write": "rw",
                    "writeonce": "rw", "read-writeonce": "rw"}


def _svd_dim(el, name):
    """Expand <dim>/<dimIncrement>/<dimIndex> into (name, extra_offset) pairs."""
    dim = el.findtext("dim")
    if not dim:
        return [(name, 0)]
    n = _int(dim)
    inc = _int(el.findtext("dimIncrement"), 4)
    idx = el.findtext("dimIndex")
    if idx and "-" in idx and "," not in idx:
        a, b = idx.split("-")
        labels = ([str(i) for i in range(int(a), int(b) + 1)] if a.strip().isdigit()
                  else [chr(c) for c in range(ord(a.strip()), ord(b.strip()) + 1)])
    elif idx:
        labels = [x.strip() for x in idx.split(",")]
    else:
        labels = [str(i) for i in range(n)]
    out = []
    for i in range(n):
        lab = labels[i] if i < len(labels) else str(i)
        nm = name.replace("[%s]", lab).replace("%s", lab)
        out.append((nm, i * inc))
    return out


def _svd_field(f, reg_access):
    if f.findtext("bitRange"):
        hi, lo = (int(x) for x in f.findtext("bitRange").strip("[]").split(":"))
    elif f.findtext("lsb") is not None:
        lo, hi = _int(f.findtext("lsb")), _int(f.findtext("msb"))
    else:
        lo = _int(f.findtext("bitOffset"))
        hi = lo + _int(f.findtext("bitWidth"), 1) - 1
    fd = {"name": f.findtext("name"), "bits": f"{hi}:{lo}" if hi != lo else lo}
    acc = (f.findtext("access") or "").lower()
    mwv = (f.findtext("modifiedWriteValues") or "").lower()
    if mwv == "onetoclear":
        fd["access"] = "w1c"
    elif mwv == "zerotoclear":
        fd["access"] = "w0c"
    elif acc in SVD_FIELD_ACCESS and SVD_FIELD_ACCESS[acc] != reg_access:
        fd["access"] = SVD_FIELD_ACCESS[acc]
    return fd


def _svd_registers(parent, defaults, prefix="", base_off=0):
    regs = []
    for el in parent:
        if el.tag == "cluster":
            for cname, coff in _svd_dim(el, el.findtext("name")):
                off = base_off + _int(el.findtext("addressOffset")) + coff
                regs += _svd_registers(el, defaults, f"{prefix}{cname}_", off)
            continue
        if el.tag != "register":
            continue
        acc_txt = (el.findtext("access") or defaults.get("access") or "read-write").lower()
        acc = SVD_FIELD_ACCESS.get(acc_txt, "rw")
        size = _int(el.findtext("size"), defaults.get("size", 32))
        reset = _int(el.findtext("resetValue"), defaults.get("reset", 0))
        fields = [_svd_field(f, acc) for f in el.findall("fields/field")]
        for rname, roff in _svd_dim(el, el.findtext("name")):
            reg = {"name": prefix + rname,
                   "offset": f"0x{base_off + _int(el.findtext('addressOffset')) + roff:X}"}
            if acc != "rw":
                reg["access"] = acc
            if reset:
                reg["reset"] = f"0x{reset:X}"
            if size != 32:
                reg["width"] = size
            if fields:
                reg["fields"] = [dict(f) for f in fields]
            regs.append(reg)
    return regs


def _svd_dedupe(regs):
    """SVD alternate registers (alternateRegister/alternateGroup, e.g. a timer's
    CCMR1_Output/CCMR1_Input) share one address: keep the first, note the rest."""
    seen, out = {}, []
    for r in regs:
        if r["offset"] in seen:
            seen[r["offset"]].setdefault("alternates", []).append(r["name"])
            continue
        seen[r["offset"]] = r
        out.append(r)
    return out


def parse_svd(path):
    """Read a CMSIS-SVD file.

    Returns {"device": name, "cpu": {...}, "peripherals": [ {name, ip_name,
    base, size, interrupts: [(name, n)], registers: [...], source} ]}.
    Peripherals that share a register layout (derivedFrom) share ip_name.
    Core peripherals in the Cortex-M private bus (>= 0xE0000000) are left out:
    the emulated CPU provides them.
    """
    root = _strip_ns(ET.parse(path).getroot())
    dev = root.findtext("name") or "device"
    ddef = {"size": _int(root.findtext("size"), 32),
            "reset": _int(root.findtext("resetValue"), 0),
            "access": root.findtext("access")}
    cpu_el = root.find("cpu")
    cpu = {}
    if cpu_el is not None:
        cpu = {"name": cpu_el.findtext("name"),
               "fpu": (cpu_el.findtext("fpuPresent") or "").lower() in ("true", "1"),
               "mpu": (cpu_el.findtext("mpuPresent") or "").lower() in ("true", "1"),
               "nvic_prio_bits": _int(cpu_el.findtext("nvicPrioBits"), 0)}
    els = {p.findtext("name"): p for p in root.findall("peripherals/peripheral")}
    out, skipped = [], []
    for name, p in els.items():
        src, chain = p, [name]
        while src.get("derivedFrom") and src.find("registers") is None:
            src = els[src.get("derivedFrom")]
            chain.append(src.findtext("name"))
        base = _int(p.findtext("baseAddress"))
        if base >= 0xE0000000:
            skipped.append(name)
            continue
        pdef = dict(ddef)
        for k, tag in (("size", "size"), ("reset", "resetValue"), ("access", "access")):
            for e in (p, src):
                if e.findtext(tag):
                    pdef[k] = _int(e.findtext(tag)) if k != "access" else e.findtext(tag)
                    break
        ab = p.find("addressBlock") or src.find("addressBlock")
        size = _int(ab.findtext("offset"), 0) + _int(ab.findtext("size"), 0x400) if ab is not None else 0x400
        irqs = []
        for i in p.findall("interrupt"):
            item = (i.findtext("name"), _int(i.findtext("value")))
            if item not in irqs:
                irqs.append(item)
        out.append({
            "name": name,
            "ip_name": chain[-1],
            "group": (p.findtext("groupName") or src.findtext("groupName") or ""),
            "description": " ".join((p.findtext("description") or src.findtext("description") or "").split()),
            "base": base,
            "size": size,
            "interrupts": irqs,
            "registers": _svd_dedupe(_svd_registers(
                src.find("registers") if src.find("registers") is not None else [], pdef)),
            "source": f"{path.rsplit('/', 1)[-1]} peripheral {name}"
                      + (f" (derivedFrom {' -> '.join(chain[1:])})" if len(chain) > 1 else ""),
        })
    return {"device": dev, "cpu": cpu, "peripherals": out, "skipped": skipped}


def svd_to_ip_blocks(dev):
    """One IP YAML dict per distinct register layout in a parsed SVD."""
    blocks = {}
    for p in dev["peripherals"]:
        if p["ip_name"] in blocks:
            continue
        blocks[p["ip_name"]] = {
            "ip_name": p["ip_name"],
            "doc": f"imported from CMSIS-SVD ({p['source']})",
            "model": "generic",
            "size": f"0x{p['size']:X}",
            "registers": p["registers"],
            "roles": {},
            "assumptions": ["imported as model: generic; choose a behaviour model and roles"],
        }
    return blocks


DEF_RX = re.compile(
    r"(?:localparam|parameter)\s+(?:\[[^\]]*\]\s*)?(?:logic\s*(?:\[[^\]]*\]\s*)?)?"
    r"(\w*(?:ADDR|OFFSET|OFS|_REG|REG_)\w*)\s*=\s*([\d']+[hHdD]?[0-9a-fA-F_]+|\d+)", re.I)
DEFINE_RX = re.compile(r"`define\s+(\w*(?:ADDR|OFFSET|OFS|REG)\w*)\s+([\d']+[hHdD]?[0-9a-fA-F_]+)", re.I)
CASE_RX = re.compile(r"^\s*(\d*'[hH][0-9a-fA-F_]+)\s*:\s*(.*)$")


def scan_rtl(paths):
    """Return candidate registers [{name, offset, source}] from RTL files."""
    found = {}
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln_no, line in enumerate(f, 1):
                for rx in (DEF_RX, DEFINE_RX):
                    for m in rx.finditer(line):
                        name = re.sub(r"^(ADDR_|REG_)|(_ADDR|_OFFSET|_OFS|_REG)$", "", m.group(1), flags=re.I)
                        off = _int(m.group(2))
                        found.setdefault(off, {"name": name.upper(), "offset": f"0x{off:02X}",
                                               "source": f"{p}:{ln_no}"})
                m = CASE_RX.match(line)
                if m:
                    off = _int(m.group(1))
                    body = m.group(2)
                    nm = re.search(r"(\w+)\s*(?:<=|=)", body) or re.search(r"=\s*(\w+)", body)
                    guess = nm.group(1).upper() if nm else f"REG_{off:02X}"
                    found.setdefault(off, {"name": guess, "offset": f"0x{off:02X}",
                                           "source": f"{p}:{ln_no} (case item)"})
    return [found[k] for k in sorted(found)]


def to_yaml(obj):
    return yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=100)
