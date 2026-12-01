"""eac command line.

  eac validate  <chip.yaml>                 check the description
  eac gen       <chip.yaml> [-o DIR]        emulator spec, C header, Renode files, report
  eac new-fw    <chip.yaml> [-o DIR]        firmware project for the chip (gcc/armclang/armcc)
  eac build     [-p eac.yaml]           build firmware with the configured toolchain
  eac flash     [-p ...] [FW]               'download' firmware into the emulated flash
  eac run       [-p ...] [FW]               boot it; console on this terminal
  eac debug     [-p ...] [FW]               boot halted with a GDB server
  eac test      [-p ...] [TEST.py ...]      run host-side test scripts (--record for cosim)
  eac cosim     [-p ...] [--sim icarus]     replay recorded tests into the chip's RTL
  eac diff      <old.yaml> <new.yaml>         what changed in the model
  eac doctor                                check CLI, QEMU, toolchains
  eac import-ipxact <comp.xml> [-o ip.yaml]  IP-XACT register map -> IP YAML
  eac rtl-scan  <file.sv ...>               candidate registers from RTL
  eac setup-qemu --qemu-src DIR             build QEMU with the eac machine (once)
"""
from __future__ import annotations

import argparse
import glob
import importlib.util
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time

import yaml

from . import image, importers, spec
from .backends import header, renode, report
from .host import emulator as em

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


# ------------------------------------------------------------- project file
class Project:
    """eac.yaml in a firmware directory (all keys optional):
         chip: path/to/chip.yaml
         toolchain: gcc | armclang | armcc
         toolchain_path: /opt/arm/bin       (directory, if not on PATH)
         build: make                        (command; gets TOOLCHAIN=... CHIP_INC=...)
         firmware: build/fw.elf
         devices: devices.py                (defines DEVICES = {...} for run/test)
         tests: tests/test_*.py
    """

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.dir = os.path.dirname(self.path)
        with open(self.path, encoding="utf-8") as f:
            self.cfg = yaml.safe_load(f) or {}

    def p(self, key, default=None):
        v = self.cfg.get(key, default)
        return os.path.normpath(os.path.join(self.dir, v)) if isinstance(v, str) and v else v

    @property
    def chip(self):
        return self.p("chip")

    @property
    def build_dir(self):
        return os.path.join(self.dir, "build", "eac")

    def devices(self):
        dp = self.p("devices")
        if not dp or not os.path.exists(dp):
            return {}
        return load_devices(dp, self.dir)


def load_devices(path, workdir):
    spec_ = importlib.util.spec_from_file_location("eac_devices", path)
    mod = importlib.util.module_from_spec(spec_)
    cwd = os.getcwd()
    os.chdir(workdir)
    try:
        spec_.loader.exec_module(mod)
        return mod.make_devices() if hasattr(mod, "make_devices") else mod.DEVICES
    finally:
        os.chdir(cwd)


def find_project(arg):
    if arg:
        return Project(arg)
    d = os.getcwd()
    while True:
        cand = os.path.join(d, "eac.yaml")
        if os.path.exists(cand):
            return Project(cand)
        nd = os.path.dirname(d)
        if nd == d:
            return None
        d = nd


# ------------------------------------------------------------- commands
def cmd_validate(a):
    chip = spec.load(a.chip)
    emu, rep = spec.normalise(chip)
    for e in rep.errors:
        print(f"ERROR   {e}")
    for w in rep.warnings:
        print(f"warning {w}")
    for x in rep.assumptions:
        print(f"assumed {x['where']}: {x['note']}")
    print(f"{'OK' if rep.ok() else 'FAILED'}: {emu.get('name')} - {len(emu.get('peripherals', []))} "
          f"peripherals, {len(rep.errors)} errors, {len(rep.warnings)} warnings, "
          f"{len(rep.assumptions)} assumptions")
    return 0 if rep.ok() else 1


def generate_all(chip_yaml, out):
    chip = spec.load(chip_yaml)
    emu, rep = spec.normalise(chip)
    if not rep.ok():
        for e in rep.errors:
            print(f"ERROR   {e}", file=sys.stderr)
        raise SystemExit(1)
    os.makedirs(out, exist_ok=True)
    files = {}
    files["chip.emu.json"] = None
    spec.write_emu_json(emu, os.path.join(out, "chip.emu.json"))
    files[f"{emu['name']}_regs.h"] = header.generate(chip, emu)
    files["model-report.md"] = report.generate(chip, emu, rep)
    for name, text in renode.generate(chip, emu, os.path.join(os.path.abspath(out), "chip.emu.json")).items():
        files[os.path.join("renode", name)] = text
    for name, text in files.items():
        if text is None:
            continue
        path = os.path.join(out, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return emu, rep, sorted(files)


def cmd_gen(a):
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.chip)), "build")
    emu, rep, files = generate_all(a.chip, out)
    print(f"generated {len(files)} files in {out}:")
    for f in files:
        print(f"  {f}")
    if rep.assumptions:
        print(f"{len(rep.assumptions)} assumption(s) to confirm: see {out}/model-report.md")
    return 0


TOOLCHAIN_MK = os.path.join(HERE, "data", "toolchain.mk")

TOOLCHAINS = {
    # name: (C compiler, how the Makefile is told)
    "gcc": "arm-none-eabi-gcc / aarch64-none-elf-gcc (or aarch64-linux-gnu-gcc)",
    "armclang": "Arm Compiler 6 (armclang + armlink, scatter file)",
    "armcc": "Arm Compiler 5 (armcc + armlink, Cortex-M/AArch32 only)",
}


def _make_path(path, cwd):
    """A path make can include on every host: relative with '/' (MSYS make on Windows does
    not take drive-letter paths), absolute only when it is on another drive."""
    try:
        return os.path.relpath(path, cwd).replace(os.sep, "/")
    except ValueError:
        return path.replace(os.sep, "/")


def cmd_new_fw(a):
    from . import scaffold
    chip = spec.load(a.chip)
    emu, rep = spec.normalise(chip)
    if not rep.ok():
        for e in rep.errors:
            print(f"ERROR   {e}", file=sys.stderr)
        return 1
    written, kept, info = scaffold.write(emu, a.chip, a.out)
    if a.toolchain and "eac.yaml" in written:
        y = os.path.join(a.out, "eac.yaml")
        txt = open(y, encoding="utf-8").read().replace("toolchain: gcc ", f"toolchain: {a.toolchain} ", 1)
        open(y, "w", encoding="utf-8").write(txt)
    print(f"{emu['name']} firmware project in {a.out} ({info['arch']}, code in {info['flash']}, "
          f"data+stack in {info['ram']}, console {info['uart'] or 'none'})")
    for f in written:
        print(f"  new   {f}")
    for f in kept:
        print(f"  kept  {f} (exists)")
    print(f"next: cd {a.out} && eac build && eac test")
    return 0


def cmd_build(a):
    pr = find_project(a.project)
    if not pr:
        print("no eac.yaml found (use -p)", file=sys.stderr)
        return 2
    out = pr.build_dir
    emu, rep, _ = generate_all(pr.chip, out)
    tc = a.toolchain or os.environ.get("EAC_TOOLCHAIN") or pr.cfg.get("toolchain", "gcc")
    if tc not in TOOLCHAINS:
        print(f"unknown toolchain {tc}; choose {', '.join(TOOLCHAINS)}", file=sys.stderr)
        return 2
    tpath = a.toolchain_path or os.environ.get("EAC_TOOLCHAIN_PATH") or pr.p("toolchain_path") or ""
    need = {"armclang": ["armclang", "armlink"], "armcc": ["armcc", "armlink"]}.get(tc, [])
    if emu["cpu"]["family"] == "m" and tc == "gcc":
        need = ["arm-none-eabi-gcc"]
    missing = [t for t in need if not shutil.which(t, path=tpath or None)]
    if missing:
        where = f"in {tpath}" if tpath else "on PATH"
        print(f"error: {', '.join(missing)} not found {where}. Set toolchain_path in eac.yaml, "
              f"--toolchain-path or EAC_TOOLCHAIN_PATH to the compiler's bin directory "
              f"(`eac doctor` lists what it finds).", file=sys.stderr)
        return 2
    cmd = shlex.split(pr.cfg.get("build", "make")) + [
        f"TOOLCHAIN={tc}", f"TOOLCHAIN_PATH={tpath}", f"CHIP_INC={out}",
        f"CHIP={emu['name']}", "EAC_MK=" + _make_path(TOOLCHAIN_MK, pr.dir)]
    print("$ " + " ".join(cmd))
    r = subprocess.run(cmd, cwd=pr.dir)
    if r.returncode:
        return r.returncode
    fw = pr.p("firmware")
    built_by = image.producer(fw) if fw and os.path.exists(fw) else None
    if built_by and built_by != tc and not (built_by == "armclang" and tc == "armcc"):
        print(f"error: asked for --toolchain {tc}, but {os.path.relpath(fw, pr.dir)} was built by "
              f"{built_by} (its .comment section says so).\n"
              f"  The build command ignores TOOLCHAIN, or it reused old objects. Make the Makefile "
              f"include $(EAC_MK) (eac's shared rules: GCC, armclang and armcc from one Makefile), "
              f"or run `eac new-fw` for a template.", file=sys.stderr)
        return 3
    print(f"firmware: {fw}" + (f" (built by {built_by})" if built_by else ""))
    return 0


def _fw_and_chip(a):
    pr = find_project(getattr(a, "project", None))
    chip = getattr(a, "chip", None) or (pr and pr.chip)
    fw = getattr(a, "firmware", None) or (pr and pr.p("firmware"))
    if not chip:
        raise SystemExit("give --chip or run inside a directory with eac.yaml")
    bdir = pr.build_dir if pr else None
    return pr, chip, fw, bdir


def cmd_flash(a):
    pr, chip, fw, bdir = _fw_and_chip(a)
    emu, _, _ = em.prepare(chip, bdir)
    out = os.path.join(bdir or os.path.join(os.path.dirname(os.path.abspath(chip)), "build"),
                       "flash.img")
    fl, placed, skipped = image.build(emu, fw, out, a.offset)
    print(f"downloaded {os.path.basename(fw)} -> {fl['name']} @0x{fl['base']:08X}: "
          f"{placed} bytes; image {out}")
    for addr, n in skipped:
        print(f"  skipped segment 0x{addr:08X} ({n} bytes): outside {fl['name']}")
    return 0


def _devices(pr, a):
    if getattr(a, "devices", None):
        return load_devices(a.devices, os.getcwd())
    return pr.devices() if pr else {}


def cmd_run(a, debug=False):
    pr, chip, fw, bdir = _fw_and_chip(a)
    e = em.Emulator(chip, firmware=fw, devices=_devices(pr, a), build_dir=bdir,
                    trace=a.trace, echo=True, load=a.load,
                    gdb_port=(a.gdb_port if debug else None), wait_gdb=debug,
                    backend=a.backend)
    e.start()
    if debug:
        print(f"[eac] halted at reset; GDB server on :{a.gdb_port}")
        print(f"[eac]   {em.which_gdb()} {fw} -ex 'target remote :{a.gdb_port}'")
    print("[eac] console attached; type to send to the UART, Ctrl-C to quit")
    start = time.monotonic()
    # stdin -> UART from a thread: select() on stdin does not work on Windows
    if sys.stdin and sys.stdin.isatty():
        def pump_stdin():
            for line in sys.stdin:
                e.uart.write(line.replace("\n", "\r"))
        threading.Thread(target=pump_stdin, daemon=True).start()
    try:
        while e.proc.poll() is None:
            if a.timeout and time.monotonic() - start > a.timeout:
                break
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        e.stop()
    return 0


def cmd_test(a):
    if a.backend:
        os.environ["EAC_BACKEND"] = a.backend
    pr = find_project(a.project)
    tests = a.tests or (sorted(glob.glob(pr.p("tests", "tests/test_*.py"))) if pr else [])
    if not tests:
        print("no tests found", file=sys.stderr)
        return 2
    rec_dir = None
    if a.record:
        rec_dir = os.path.join(pr.build_dir, "cosim", "traces")
        os.makedirs(rec_dir, exist_ok=True)
        for old in glob.glob(os.path.join(rec_dir, "*.jsonl")):
            os.remove(old)
    ok = run = 0
    for t in tests:
        sp = importlib.util.spec_from_file_location(os.path.basename(t)[:-3], t)
        mod = importlib.util.module_from_spec(sp)
        sp.loader.exec_module(mod)
        fns = [getattr(mod, n) for n in dir(mod) if n.startswith("test_")]
        for fn in fns:
            name = f"{os.path.basename(t)}::{fn.__name__}"
            if a.k and a.k not in name:
                continue
            run += 1
            if rec_dir:
                os.environ["EAC_TRACE_FILE"] = os.path.join(
                    rec_dir, f"{os.path.basename(t)[:-3]}__{fn.__name__}.jsonl")
            t_start = time.monotonic()
            try:
                fn(pr)
                ok += 1
                print(f"PASS {name} ({time.monotonic()-t_start:.1f}s)")
            except Exception as ex:
                print(f"FAIL {name}: {ex}")
                if a.verbose:
                    import traceback
                    traceback.print_exc()
            finally:
                os.environ.pop("EAC_TRACE_FILE", None)
    print(f"{ok} passed")
    if rec_dir:
        print(f"recorded {run} test(s) for eac cosim: {rec_dir}")
    return 0 if (ok == run if a.k else all_passed(ok, tests)) else 1


def all_passed(ok, tests):
    n = 0
    for t in tests:
        with open(t, encoding="utf-8") as f:
            n += sum(1 for ln in f if ln.startswith("def test_"))
    return ok == n


def cmd_cosim(a):
    from . import cosim
    pr = find_project(a.project)
    if not pr:
        print("no eac.yaml found", file=sys.stderr)
        return 2
    try:
        return cosim.run(pr, sim=a.sim, only=a.k, budget=a.budget)
    except cosim.CosimError as ex:
        print(f"eac cosim: {ex}", file=sys.stderr)
        return 2


_PY_CHECK = r"""
import importlib, sys
ok = False
for pkg in ("distlib", "pip._vendor.distlib"):
    try:
        importlib.import_module(pkg + ".scripts")
        ok = hasattr(importlib.import_module(pkg + ".version"), "LegacyMatcher")
    except ImportError:
        continue
    if ok:
        break
if ok and sys.argv[1] == "meson":
    try:
        import mesonbuild  # noqa
    except ImportError:
        ok = False
sys.exit(0 if ok else 1)
"""


def _configure_python(src):
    """A Python that QEMU 8.2's configure can use: it imports distlib (scripts + version with
    LegacyMatcher; pip >= 24.1 vendors only part of it) and, when the source has no bundled
    meson wheel (Debian's +ds tarball strips python/wheels), the meson package."""
    need = "meson" if not glob.glob(os.path.join(src, "python", "wheels", "meson-*.whl")) else "-"
    cands = [sys.executable] + [p for p in ("/usr/bin/python3",) if os.path.exists(p) and p != sys.executable]
    for py in cands:
        if subprocess.call([py, "-c", _PY_CHECK, need], stderr=subprocess.DEVNULL) == 0:
            return py
    pkgs = ["distlib>=0.3.6,<0.4"] + (["meson==1.2.3"] if need == "meson" else [])
    print(f"QEMU's configure needs {' and '.join(pkgs)} in its Python; installing into {sys.executable}")
    if subprocess.call([sys.executable, "-m", "pip", "install", "-q", *pkgs]) == 0 and \
            subprocess.call([sys.executable, "-c", _PY_CHECK, need]) == 0:
        return sys.executable
    return None


def cmd_setup_qemu(a):
    src = os.path.abspath(a.qemu_src)
    if not os.path.exists(os.path.join(src, "configure")):
        print(f"error: {src} is not a QEMU source tree (no configure). Use the QEMU 8.2.x release "
              "tarball or `apt-get source qemu` (Ubuntu 24.04).", file=sys.stderr)
        return 2
    win = sys.platform == "win32"        # MSYS2/MinGW Python on Windows
    sh = ["sh"] if win else []
    missing = [t for t in ("ninja", "pkg-config", "make") if not shutil.which(t)]
    if missing:
        print(f"error: {', '.join(missing)} not found. Build dependencies (Ubuntu): sudo apt-get install "
              "ninja-build meson pkg-config libglib2.0-dev libpixman-1-dev libfdt-dev flex bison "
              "python3-venv; Windows: see /eac:setup", file=sys.stderr)
        return 2
    py = None if win else _configure_python(src)
    if not win and py is None:
        print('error: no Python here can run QEMU\'s configure. Run `pip install "distlib<0.4" '
              'meson==1.2.3` (or use the QEMU release tarball, which bundles meson) and retry.',
              file=sys.stderr)
        return 2
    subprocess.check_call(sh + [os.path.join(ROOT, "runtime", "qemu", "install.sh"), src])
    b = os.path.join(src, "build")
    try:
        if not os.path.exists(os.path.join(b, "build.ninja")):
            os.makedirs(b, exist_ok=True)
            subprocess.check_call(sh + ["../configure", "--target-list=aarch64-softmmu"]
                                  + ([] if win else [f"--python={py}"]) + [
                                   "--without-default-features", "--disable-docs",
                                   "--disable-werror", "--disable-install-blobs",
                                   "--enable-fdt=system"], cwd=b)
        exe = "qemu-system-aarch64" + (".exe" if win else "")
        subprocess.check_call(["ninja", f"-j{os.cpu_count() or 4}", exe], cwd=b)
    except subprocess.CalledProcessError as ex:
        step = "configure" if "configure" in " ".join(map(str, ex.cmd)) else "build"
        print(f"error: QEMU {step} failed (exit {ex.returncode}); the reason is in the output above"
              + (f" and in {os.path.join(b, 'meson-logs', 'meson-log.txt')}" if step == "configure" else "")
              + ". Missing development packages are the usual cause (see /eac:setup). "
              "Fix it and run the same command again.", file=sys.stderr)
        if step == "configure" and os.path.isdir(b) and not os.path.exists(os.path.join(b, "build.ninja")):
            shutil.rmtree(b, ignore_errors=True)
        return 1
    q = os.path.join(b, exe)
    cfg = em.load_config()
    cfg["qemu"] = q
    em.save_config(cfg)
    print(f"QEMU with eac machine: {q} (saved to {em.CONFIG})")
    return 0


def cmd_import_ipxact(a):
    blocks = importers.import_ipxact(a.xml)
    text = importers.to_yaml(blocks[0] if len(blocks) == 1 else blocks)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"wrote {a.out} ({sum(len(b['registers']) for b in blocks)} registers); "
              "next: pick a model and roles")
    else:
        print(text)
    return 0


def cmd_rtl_scan(a):
    regs = importers.scan_rtl(a.files)
    print(f"# {len(regs)} candidate registers from RTL - verify names/access by reading the RTL")
    print(importers.to_yaml({"registers": regs}))
    return 0


def _index(emu):
    out = {"cpu": dict(emu["cpu"])}
    for m in emu["memory"]:
        out[f"memory {m['name']}"] = {k: m[k] for k in ("kind", "base", "size")}
    for p in emu["peripherals"]:
        out[p["name"]] = {k: p.get(k) for k in ("model", "ip", "base", "size", "irq", "clock_hz")
                          if k in p}
        for r in p.get("regs", []):
            out[f"{p['name']}.{r['name']}"] = {k: r[k] for k in
                                               ("offset", "reset", "wmask", "w1c", "trigger", "flags")}
        if p.get("bind"):
            names = {i + 1: r["name"] for i, r in enumerate(p.get("regs", []))}
            out[f"{p['name']} roles"] = {role: f"{names.get(b[0], '?')}&0x{b[1]:X}"
                                         for role, b in p["bind"].items()}
    return out


HEX_FIELDS = {"base", "size", "offset", "reset", "wmask", "w1c", "trigger", "reset_vector",
              "dist_base", "cpu_base"}


def _fmt(v, field=""):
    if isinstance(v, int) and not isinstance(v, bool) and field in HEX_FIELDS:
        return f"0x{v:X}"
    return str(v)


def cmd_diff(a):
    sides = []
    for path in (a.old, a.new):
        emu, rep = spec.normalise(spec.load(path))
        if not rep.ok():
            print(f"{path}: has errors; run eac validate", file=sys.stderr)
            return 2
        sides.append(_index(emu))
    old, new = sides
    n = 0
    for key in sorted(set(old) | set(new), key=lambda k: (k.split(".")[0], k)):
        if key not in new:
            print(f"- {key}")
            n += 1
        elif key not in old:
            print(f"+ {key}")
            n += 1
        else:
            for f in sorted(set(old[key]) | set(new[key])):
                o, w = old[key].get(f), new[key].get(f)
                if o != w:
                    print(f"~ {key}.{f}: {_fmt(o, f)} -> {_fmt(w, f)}")
                    n += 1
    print(f"{n} change(s)")
    return 0


def cmd_doctor(a):
    import shutil
    ok = True
    print(f"{'eac':<12} {HERE}")
    try:
        q = em.find_qemu()
        r = subprocess.run([q, "-M", "help"], capture_output=True, text=True, timeout=30)
        import re
        has = re.search(r"^eac\s", r.stdout, re.M) is not None
        print(f"qemu         {q} ({'eac machine OK' if has else 'NO eac machine'})")
        ok = ok and has
    except Exception as ex:
        print(f"qemu         MISSING: {ex}")
        ok = False
    try:
        print(f"{'renode':<12} {em.find_renode()}")
    except RuntimeError:
        print(f"{'renode':<12} - (optional second emulator: Renode 1.15 portable; set EAC_RENODE "
              f"or \"renode\" in {em.CONFIG})")
    for label, names in (("gcc (M/A32)", ["arm-none-eabi-gcc"]),
                         ("gcc (A64)", ["aarch64-none-elf-gcc", "aarch64-linux-gnu-gcc"]),
                         ("armclang", ["armclang"]), ("armcc", ["armcc"]), ("armlink", ["armlink"]),
                         ("gdb", ["gdb-multiarch", "arm-none-eabi-gdb", "aarch64-none-elf-gdb"])):
        found = next((shutil.which(n) for n in names if shutil.which(n)), None)
        print(f"{label:<12} {found or '-'}")
    try:
        import cocotb
        cv = cocotb.__version__
    except ImportError:
        cv = None
    sims = [n for n in ("iverilog", "verilator") if shutil.which(n)]
    print(f"{'cosim':<12} " + (f"cocotb {cv}, " + (", ".join(sims) or "no simulator (iverilog)")
                               if cv else "- (optional: pip install cocotb; iverilog)"))
    print("OK" if ok else "NOT READY: run `eac setup-qemu --qemu-src <dir>` (see /eac:setup)")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="eac", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("validate")
    s.add_argument("chip")
    s.set_defaults(fn=cmd_validate)

    s = sub.add_parser("gen")
    s.add_argument("chip")
    s.add_argument("-o", "--out")
    s.set_defaults(fn=cmd_gen)

    s = sub.add_parser("new-fw", help="new firmware project for a chip (Makefile, link.ld + "
                       "scatter, startup, UART hello, first test)")
    s.add_argument("chip")
    s.add_argument("-o", "--out", default="firmware")
    s.add_argument("--toolchain", choices=list(TOOLCHAINS))
    s.set_defaults(fn=cmd_new_fw)

    s = sub.add_parser("build")
    s.add_argument("-p", "--project")
    s.add_argument("--toolchain", choices=list(TOOLCHAINS))
    s.add_argument("--toolchain-path")
    s.set_defaults(fn=cmd_build)

    for name, fn in (("flash", cmd_flash), ("run", cmd_run), ("debug", None)):
        s = sub.add_parser(name)
        s.add_argument("firmware", nargs="?")
        s.add_argument("-p", "--project")
        s.add_argument("--chip")
        if name == "flash":
            s.add_argument("--offset", type=lambda x: int(x, 0), default=0,
                           help="offset in flash for raw .bin files")
            s.set_defaults(fn=fn)
        else:
            s.add_argument("--devices", help="python file defining DEVICES")
            s.add_argument("--trace", action="store_true", help="log every register access")
            s.add_argument("--load", choices=["flash", "elf"], default="flash",
                           help="flash: download into flash and boot from reset (default); "
                                "elf: load sections directly")
            s.add_argument("--timeout", type=float, default=0)
            s.add_argument("--gdb-port", type=int, default=1234)
            s.add_argument("--backend", choices=["qemu", "renode"],
                           help="emulator to run on (default qemu, or EAC_BACKEND)")
            s.set_defaults(fn=(lambda a: cmd_run(a, debug=True)) if name == "debug" else fn)

    s = sub.add_parser("test")
    s.add_argument("tests", nargs="*")
    s.add_argument("-p", "--project")
    s.add_argument("--backend", choices=["qemu", "renode"],
                   help="run every test on this emulator (sets EAC_BACKEND)")
    s.add_argument("-k", help="run only tests whose file::name contains this text")
    s.add_argument("--record", action="store_true",
                   help="record each test's register accesses and bus transactions "
                        "(build/cosim/traces) for eac cosim")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_test)

    s = sub.add_parser("cosim", help="replay `eac test --record` recordings into the RTL "
                                     "(cocotb + Icarus/Verilator) and compare")
    s.add_argument("-p", "--project")
    s.add_argument("--sim", choices=["icarus", "verilator"], default="icarus")
    s.add_argument("-k", help="only recordings whose name contains this text")
    s.add_argument("--budget", type=int, help="max clock cycles to wait for a read value / irq")
    s.set_defaults(fn=cmd_cosim)

    s = sub.add_parser("diff", help="what changed in the model between two chip.yaml versions")
    s.add_argument("old")
    s.add_argument("new")
    s.set_defaults(fn=cmd_diff)

    s = sub.add_parser("doctor", help="check CLI, QEMU and toolchains")
    s.set_defaults(fn=cmd_doctor)

    s = sub.add_parser("import-ipxact", help="IP-XACT component XML -> eac IP YAML")
    s.add_argument("xml")
    s.add_argument("-o", "--out")
    s.set_defaults(fn=cmd_import_ipxact)

    s = sub.add_parser("rtl-scan", help="list candidate registers found in Verilog/SV")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_rtl_scan)

    s = sub.add_parser("setup-qemu")
    s.add_argument("--qemu-src", required=True, help="QEMU 8.2.x source tree")
    s.set_defaults(fn=cmd_setup_qemu)

    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (spec.SpecError, RuntimeError, FileNotFoundError) as ex:
        print(f"eac: {ex}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
