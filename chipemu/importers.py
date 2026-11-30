"""Turn machine-readable design sources into chipemu IP YAML skeletons.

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
    return int(t, 0) if t else default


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
