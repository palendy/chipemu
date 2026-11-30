"""eac cosim: check the emulator against the chip's RTL.

`eac test --record` writes, per test, every peripheral register access,
interrupt line change, GPIO output change and external-bus transaction the
emulator produced. `eac cosim` replays each recording into an RTL
simulation of the peripheral subsystem (cocotb with Icarus Verilog or
Verilator):

  * every register write is applied on the RTL bus;
  * every register read is done on the RTL bus and compared with the value
    the firmware saw on the emulator. A different value is waited for (the
    RTL takes real clock cycles where the emulator is instant) and is a
    mismatch only if the RTL never shows it;
  * interrupt lines must reach the level the emulator had;
  * I2C, SPI and UART pins are driven and checked by bit-level models that
    expect exactly the transactions the emulator's board devices saw;
  * GPIO outputs must reach the emulator's levels.

The RTL side is described in chip.yaml under `rtl:` (see spec-format.md).
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import sys

from .. import spec as specmod


class CosimError(Exception):
    pass


def parse_filelist(path, seen=None):
    """Verilog file list: files, +incdir+DIR, +define+X=Y, -f other.f; paths
    are relative to the list file. Returns (files, incdirs, defines)."""
    seen = seen if seen is not None else set()
    path = os.path.abspath(path)
    if path in seen:
        return [], [], {}
    seen.add(path)
    base = os.path.dirname(path)
    files, incs, defs = [], [], {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.split("//", 1)[0].strip()
            if not ln:
                continue
            if ln.startswith("+incdir+"):
                for d in ln[len("+incdir+"):].split("+"):
                    if d:
                        incs.append(os.path.normpath(os.path.join(base, d)))
            elif ln.startswith("+define+"):
                for d in ln[len("+define+"):].split("+"):
                    k, _, v = d.partition("=")
                    if k:
                        defs[k] = v if v else 1
            elif ln.startswith("-f "):
                f2, i2, d2 = parse_filelist(os.path.join(base, ln[3:].strip()), seen)
                files += f2
                incs += i2
                defs.update(d2)
            else:
                files.append(os.path.normpath(os.path.join(base, ln)))
    return files, incs, defs


def load_rtl_config(chip_yaml):
    chip = specmod.load(chip_yaml)
    rtl = chip.get("rtl")
    if not rtl:
        raise CosimError(f"{chip_yaml}: no `rtl:` section (RTL files, top module, bus and pins)")
    here = os.path.dirname(os.path.abspath(chip_yaml))
    cfg = dict(rtl)
    for k in ("files",):
        if k not in cfg:
            raise CosimError(f"rtl.{k} is required")
    lists = cfg["files"] if isinstance(cfg["files"], list) else [cfg["files"]]
    files, incs, defs = [], [], {}
    for item in lists:
        p = os.path.join(here, item)
        if p.endswith(".f"):
            f2, i2, d2 = parse_filelist(p)
            files += f2
            incs += i2
            defs.update(d2)
        else:
            files.append(os.path.normpath(p))
    missing = [f for f in files if not os.path.exists(f)]
    if missing:
        raise CosimError("RTL files not found (fetch the IP first?): " + ", ".join(missing[:5]))
    defs.update(cfg.get("defines") or {})
    if "top" not in cfg:
        raise CosimError("rtl.top is required (the module whose bus port the CPU drives)")
    cfg["_files"], cfg["_incs"], cfg["_defs"] = files, incs, defs
    return chip, cfg


def run(project, sim="icarus", only=None, budget=None, out=sys.stdout):
    """Replay every recorded test of `project` into the RTL. Returns 0 if all match."""
    try:
        from cocotb.runner import get_runner
    except ImportError as e:
        raise CosimError("cocotb is not installed: pip install cocotb (and Icarus Verilog or "
                         "Verilator)") from e
    chip_yaml = project.chip
    chip, cfg = load_rtl_config(chip_yaml)
    traces = sorted(glob.glob(os.path.join(project.build_dir, "cosim", "traces", "*.jsonl")))
    if only:
        traces = [t for t in traces if only in os.path.basename(t)]
    if not traces:
        raise CosimError("no recordings: run `eac test --record` first")
    emu_json = os.path.join(project.build_dir, "chip.emu.json")
    if not os.path.exists(emu_json):
        raise CosimError(f"{emu_json} missing: run eac build or eac gen first")

    if PKG_ROOT not in sys.path:
        sys.path.insert(0, PKG_ROOT)      # the simulator's Python must import eac.cosim.replay
    cdir = os.path.join(project.build_dir, "cosim")
    bdir = os.path.join(cdir, f"sim_{sim}")
    os.makedirs(cdir, exist_ok=True)
    runner = get_runner(sim)
    build_args = []
    sources = list(cfg["_files"])
    hdl_clock = False
    if sim == "verilator":
        build_args = ["--no-timing", "-Wno-fatal", "-Wno-lint", "-Wno-style"]
    elif sim == "icarus":
        # A clock toggled from Python costs two callbacks per cycle and makes
        # Icarus ~20x slower; generate it in Verilog as a second root module.
        clk = cfg.get("clock") or {}
        hz = int(clk.get("hz") or chip.get("cpu", {}).get("clock_hz") or 0)
        port = clk.get("port")
        if hz and port and re.fullmatch(r"[A-Za-z_]\w*", port):
            gen = os.path.join(cdir, "eac_clkgen.v")
            half = 1e9 / hz / 2
            text = ("`timescale 1ns/1ps\n// generated by eac cosim: the RTL clock\n"
                    "module eac_clkgen;\n  reg c = 1'b0;\n"
                    f"  always #({half:.6f}) c = ~c;\n"
                    f"  initial force {cfg['top']}.{port} = c;\nendmodule\n")
            if not os.path.exists(gen) or open(gen).read() != text:
                with open(gen, "w") as f:
                    f.write(text)
            sources.append(gen)
            build_args = ["-s", "eac_clkgen"]
            hdl_clock = True
    runner.build(verilog_sources=sources, includes=cfg["_incs"], defines=cfg["_defs"],
                 hdl_toplevel=cfg["top"], build_dir=bdir, timescale=("1ns", "1ps"),
                 build_args=build_args, always=False,
                 log_file=os.path.join(cdir, f"build_{sim}.log"))
    rc = 0
    rows = []
    for t in traces:
        name = os.path.basename(t)[:-6]
        rep_json = os.path.join(cdir, f"{name}.json")
        if os.path.exists(rep_json):
            os.remove(rep_json)
        conf = {"rtl": {k: v for k, v in cfg.items() if not k.startswith("_")},
                "emu_json": emu_json, "trace": t, "report": rep_json, "hdl_clock": hdl_clock,
                "budget": budget or cfg.get("wait_budget_cycles", 500_000)}
        cpath = os.path.join(cdir, f"{name}.conf.json")
        with open(cpath, "w") as f:
            json.dump(conf, f)
        tdir = os.path.join(cdir, f"run_{name}")
        os.makedirs(tdir, exist_ok=True)
        runner.test(test_module="eac.cosim.replay", hdl_toplevel=cfg["top"],
                    build_dir=bdir, test_dir=tdir, extra_env=sim_env(cpath),
                    results_xml=os.path.join(tdir, "results.xml"),
                    log_file=os.path.join(tdir, "sim.log"))
        if not os.path.exists(rep_json):
            print(f"FAIL {name}: the RTL simulation did not finish (see {tdir}/sim.log)", file=out)
            log = os.path.join(tdir, "sim.log")
            if os.path.exists(log):
                with open(log, errors="replace") as f:
                    tail = [ln for ln in f.read().splitlines() if "ResourceWarning" not in ln][-25:]
                print("\n".join("    | " + ln for ln in tail), file=out)
            rc = 1
            continue
        rep = json.load(open(rep_json))
        md = os.path.join(cdir, f"{name}.md")
        with open(md, "w") as f:
            f.write(report_markdown(name, rep))
        ok = rep["verdict"] == "MATCH"
        rc |= 0 if ok else 1
        rows.append((name, rep))
        print(f"{'MATCH' if ok else 'DIFF '} {name}: {summary_line(rep)}  ({md})", file=out)
    return rc


def sim_env(conf_path):
    """Environment for the simulator's embedded Python. The cocotb runner sets
    PYTHONPATH from sys.path, and an editable install is not on sys.path (it
    is an import hook), so run() puts this package's root there first."""
    return {"EAC_COSIM": conf_path, "PYGPI_PYTHON_BIN": sys.executable}


PKG_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def summary_line(rep):
    s = rep["stats"]
    parts = [f"{s['reads']} reads ({s['reads_exact']} at once, {s['reads_waited']} after waiting, "
             f"{s['reads_skipped']} not compared, {len(rep['mismatches'])} mismatched; "
             f"{s.get('reads_polled', 0)} polling re-reads folded)",
             f"{s['writes']} writes"]
    for k in ("irq", "i2c", "spi", "uart_tx", "uart_rx", "gpio"):
        if k in s and s[k]["total"]:
            parts.append(f"{k} {s[k]['ok']}/{s[k]['total']}")
    return ", ".join(parts)


def report_markdown(name, rep):
    L = [f"# cosim {name}: {rep['verdict']}", "",
         f"RTL: `{rep['top']}` ({rep['simulator']}), recording `{rep['trace']}`.", "",
         summary_line(rep), ""]
    if rep["mismatches"]:
        L += ["## Mismatches", "", "| # | event | access | emulator | RTL | note |", "|---|---|---|---|---|---|"]
        for m in rep["mismatches"][:50]:
            L.append(f"| {m['n']} | {m['event']} | {m['what']} | {m.get('emu', '')} | {m.get('rtl', '')} | "
                     f"{m.get('note', '')} |")
        if len(rep["mismatches"]) > 50:
            L.append(f"\n{len(rep['mismatches']) - 50} more in the JSON report.")
        L.append("")
    if rep.get("repeats"):
        L += ["Later reads that differed only in bits already listed above: " +
              ", ".join(f"{k} x{v}" for k, v in sorted(rep["repeats"].items())) + ".", ""]
    if rep.get("waits"):
        L += ["## Where the RTL took time (emulator is instant)", "",
              "| register | reads that waited | longest wait (cycles) |", "|---|---|---|"]
        for k, v in sorted(rep["waits"].items(), key=lambda kv: -kv[1]["max"])[:20]:
            L.append(f"| {k} | {v['n']} | {v['max']} |")
        L.append("")
    if rep.get("timing"):
        L += ["## Interrupt timing", "", "| line | events | emulator period | RTL period |", "|---|---|---|---|"]
        for k, v in rep["timing"].items():
            L.append(f"| {k} | {v['n']} | {v['emu_us']} us | {v['rtl_us']} us |")
        L.append("")
    if rep.get("notes"):
        L += ["## Notes", ""] + [f"- {n}" for n in rep["notes"]] + [""]
    return "\n".join(L)
