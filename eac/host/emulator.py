"""Launch the emulated chip and talk to it from Python (tests, scripts, CLI)."""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

from .. import image, spec
from .bridge import Bridge

CONFIG = os.path.expanduser(os.environ.get("EAC_HOME", "~/.eac")) + "/config.json"


def load_config():
    try:
        with open(CONFIG) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=1)


def find_qemu():
    q = os.environ.get("EAC_QEMU") or load_config().get("qemu")
    if q and os.path.exists(q):
        return q
    raise RuntimeError("QEMU with the eac machine not found. Run `eac setup-qemu` "
                       "or set EAC_QEMU to its qemu-system-aarch64.")


def find_renode():
    r = os.environ.get("EAC_RENODE") or load_config().get("renode") or shutil.which("renode")
    if r and os.path.exists(r):
        return r
    raise RuntimeError("Renode not found. Set EAC_RENODE or `renode` in ~/.eac/config.json "
                       "to the renode launcher (Renode 1.15+, dotnet portable build).")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def prepare(chip_yaml, build_dir=None):
    """Validate chip.yaml and write chip.emu.json; returns (emu, json_path, report)."""
    chip = spec.load(chip_yaml)
    emu, rep = spec.normalise(chip)
    if not rep.ok():
        raise spec.SpecError("chip description has errors:\n  " + "\n  ".join(rep.errors))
    build_dir = build_dir or os.path.join(os.path.dirname(os.path.abspath(chip_yaml)),
                                          "build")
    os.makedirs(build_dir, exist_ok=True)
    path = os.path.join(build_dir, "chip.emu.json")
    spec.write_emu_json(emu, path)
    return emu, path, rep


class Uart:
    """One chip UART, reachable as a TCP socket the emulator connects to."""

    def __init__(self, name, echo=False, connect_port=None):
        """QEMU connects to us (server); with connect_port we connect to the
        emulator instead (Renode's socket terminal is the server)."""
        self.name = name
        self.echo = echo
        self.buf = bytearray()
        self.pos = 0
        self._cv = threading.Condition()
        self.conn = None
        self._srv = None
        self.connect_port = connect_port
        if connect_port is None:
            self._srv = socket.socket()
            self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._srv.bind(("127.0.0.1", 0))
            self._srv.listen(1)
            self.port = self._srv.getsockname()[1]
        else:
            self.port = connect_port
        self._stop = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        if self._srv is not None:
            try:
                self.conn, _ = self._srv.accept()
            except OSError:
                return
        else:
            end = time.monotonic() + 60
            while not self._stop and time.monotonic() < end:
                try:
                    self.conn = socket.create_connection(("127.0.0.1", self.connect_port), timeout=1)
                    self.conn.settimeout(None)
                    break
                except OSError:
                    time.sleep(0.1)
            if self.conn is None:
                return
        while True:
            try:
                d = self.conn.recv(4096)
            except OSError:
                break
            if not d:
                break
            if self.echo:
                sys.stdout.write(d.decode("utf-8", "replace"))
                sys.stdout.flush()
            with self._cv:
                self.buf += d
                self._cv.notify_all()

    def write(self, data: bytes | str):
        if isinstance(data, str):
            data = data.encode()
        for _ in range(600):
            if self.conn:
                break
            time.sleep(0.05)
        self.conn.sendall(data)

    def expect(self, pattern, timeout=10.0):
        """Wait until regex `pattern` appears in output after the last match."""
        rx = re.compile(pattern.encode() if isinstance(pattern, str) else pattern)
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                m = rx.search(self.buf, self.pos)
                if m:
                    self.pos = m.end()
                    return m
                left = end - time.monotonic()
                if left <= 0:
                    tail = self.buf[-800:].decode("utf-8", "replace")
                    raise TimeoutError(f"{self.name}: {pattern!r} not seen in {timeout}s. "
                                       f"Last output:\n{tail}")
                self._cv.wait(left)

    @property
    def text(self):
        return self.buf.decode("utf-8", "replace")

    def close(self):
        self._stop = True
        for s in (self.conn, self._srv):
            try:
                s and s.close()
            except OSError:
                pass


class Emulator:
    """
    with Emulator("chip.yaml", firmware="fw.elf", devices={...}) as emu:
        emu.uart.expect("boot ok")
    """

    def __init__(self, chip_yaml, firmware=None, flash_image=None, devices=None,
                 build_dir=None, gdb_port=None, wait_gdb=False, trace=False,
                 echo=False, extra_args=(), qemu=None, load="flash", backend=None):
        self.chip_yaml = chip_yaml
        self.firmware = firmware
        self.flash_image = flash_image
        self.devices = devices or {}
        self.build_dir = build_dir
        self.gdb_port = gdb_port
        self.wait_gdb = wait_gdb
        self.trace = trace
        self.echo = echo
        self.extra_args = list(extra_args)
        self.qemu = qemu
        self.load = load          # "flash": download into flash image; "elf": -kernel
        self.backend = backend or os.environ.get("EAC_BACKEND", "qemu")
        self.proc = None
        self.uarts = {}
        self.env = {}

    @property
    def uart(self):
        return next(iter(self.uarts.values()))

    def _host_models(self, emu):
        from . import models
        self.host_ctx = models.HostContext(self.devices, self.bridge.notify, bus=self.bridge.handle)
        for p in emu["peripherals"]:
            if p["model"] == "host":
                hm = models.create(p, self.host_ctx, project_dir=os.getcwd(),
                                   chip_dir=os.path.dirname(os.path.abspath(self.chip_yaml)))
                self.host_ctx.hosts[p["name"]] = hm
                self.bridge.hosts[p["name"]] = hm
        self.hosts = self.host_ctx.hosts

    def _flash_image(self, emu, bdir):
        img = self.flash_image
        if self.firmware and self.load == "flash":
            img = os.path.join(bdir, "flash.img")
            fl, placed, skipped = image.build(emu, self.firmware, img)
            if skipped:
                print(f"[eac] note: {len(skipped)} segment(s) outside {fl['name']} not "
                      "downloaded: " + ", ".join(f"0x{a:x}+{n}" for a, n in skipped),
                      file=sys.stderr)
        return img

    def renode_command_line(self):
        """Renode: the same chip.emu.json, board devices and bridge, run by the
        eac Renode runtime (runtime/renode/EacPeriph.cs)."""
        from ..backends import renode as rb
        emu, jpath, _ = prepare(self.chip_yaml, self.build_dir)
        self.emu = emu
        bdir = os.path.dirname(jpath)
        rdir = os.path.join(bdir, "renode")
        os.makedirs(rdir, exist_ok=True)
        files = rb.generate(None, emu, jpath)
        repl = os.path.join(rdir, f"{emu['name']}.repl")
        with open(repl, "w") as f:
            f.write(files[f"{emu['name']}.repl"])
        self.bridge = Bridge(self.devices)
        # Renode prints its monitor prompt without a newline, so the next line on the
        # same stream (a trace line, a log line) can start with "(name) ".
        self._prompt = re.compile(r"^(?:\((?:monitor|%s)\) )+" % re.escape(emu["name"]))
        self._host_models(emu)
        self.env = {"EAC_BRIDGE_PORT": str(self.bridge.port),
                    "EAC_ASYNC_PORT": str(self.bridge.async_port)}
        L = [f"include @{rb.RUNTIME_CS}", f'mach create "{emu["name"]}"',
             f"machine LoadPlatformDescription @{repl}"] + rb.monitor_lines(emu)
        for p in sorted((p for p in emu["peripherals"] if "uart_index" in p),
                        key=lambda p: p["uart_index"]):
            port = free_port()
            self.uarts[p["name"]] = Uart(p["name"], echo=self.echo, connect_port=port)
            L += [f'emulation CreateServerSocketTerminal {port} "term_{p["name"]}" false',
                  f'connector Connect sysbus.{p["name"]} term_{p["name"]}']
        cpu = emu["cpu"]
        boot = next(m for m in emu["memory"] if m["kind"] in ("flash", "rom")
                    and m["base"] <= cpu["reset_vector"] < m["base"] + m["size"])
        img = self._flash_image(emu, bdir)
        cpuname = "sysbus.cpu" if cpu["family"] == "m" else "sysbus.cpu0"
        if img:
            L.append(f"sysbus LoadBinary @{img} 0x{boot['base']:x}")
        elif self.firmware:
            L.append(f"sysbus LoadELF @{os.path.abspath(self.firmware)}")
        if cpu["family"] == "m":
            L.append(f"{cpuname} VectorTableOffset 0x{cpu['reset_vector']:x}")
        else:
            L.append(f"{cpuname} PC 0x{cpu['reset_vector']:x}")
        if self.gdb_port:
            L.append(f"machine StartGdbServer {self.gdb_port}")
        if not (self.gdb_port and self.wait_gdb):
            L.append("start")
        resc = os.path.join(rdir, "run.resc")
        with open(resc, "w") as f:
            f.write("\n".join(L) + "\n")
        return [find_renode(), "--disable-gui", "--console", "--plain", "-e", f"include @{resc}"]

    def command_line(self):
        if self.backend == "renode":
            return self.renode_command_line()
        emu, jpath, _ = prepare(self.chip_yaml, self.build_dir)
        self.emu = emu
        bdir = os.path.dirname(jpath)
        qemu = self.qemu or find_qemu()
        args = [qemu, "-M", f"eac,spec={jpath}", "-display", "none",
                "-monitor", "none", "-nodefaults"]
        uart_names = sorted((p for p in emu["peripherals"] if "uart_index" in p),
                            key=lambda p: p["uart_index"])
        for p in uart_names:
            u = Uart(p["name"], echo=self.echo)
            self.uarts[p["name"]] = u
            cid = f"ser{p['uart_index']}"
            args += ["-chardev", f"socket,id={cid},host=127.0.0.1,port={u.port}",
                     "-serial", f"chardev:{cid}"]
        self.bridge = Bridge(self.devices)
        args += ["-chardev", f"socket,id=eac,host=127.0.0.1,port={self.bridge.port}",
                 "-chardev", f"socket,id=eac-async,host=127.0.0.1,port={self.bridge.async_port}"]
        # peripherals modelled in Python on the PC (model: host)
        self._host_models(emu)
        img = self._flash_image(emu, bdir)
        if img:
            args[2] += f",flash={img}"
        if self.firmware and self.load == "elf":
            args += ["-kernel", self.firmware]
        if self.gdb_port:
            args += ["-gdb", f"tcp::{self.gdb_port}"]
            if self.wait_gdb:
                args.append("-S")
        return args + self.extra_args

    def start(self):
        args = self.command_line()
        env = dict(os.environ)
        env.update(self.env)
        rec = env.get("EAC_TRACE_FILE")
        if rec:
            with open(rec, "a") as f:     # a new power-on in the recording
                f.write(json.dumps({"t": "start", "chip": os.path.abspath(self.chip_yaml),
                                    "firmware": os.path.abspath(self.firmware or "")},
                                   separators=(",", ":")) + "\n")
        if self.trace:
            env["EAC_TRACE"] = "1"
        self.stderr_lines = []
        # Renode's console exits on stdin EOF: give it a pipe we never close
        stdin = subprocess.PIPE if self.backend == "renode" else subprocess.DEVNULL
        self.proc = subprocess.Popen(args, stdin=stdin, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=env)
        self._running = threading.Event()
        threading.Thread(target=self._pump, daemon=True).start()
        if self.backend == "renode" and not (self.gdb_port and self.wait_gdb):
            # Renode compiles the runtime and builds the machine before it runs:
            # return only once the CPU is actually running, like QEMU
            if not self._running.wait(120) or self.proc.poll() is not None:
                tail = "\n".join(self.stderr_lines[-15:])
                self.stop()
                raise RuntimeError(f"Renode did not start the machine:\n{tail}")
        return self

    def _pump(self):
        for ln in self.proc.stdout:
            raw = s = ln.decode("utf-8", "replace").rstrip()
            if getattr(self, "_prompt", None) is not None:
                s = self._prompt.sub("", s)
            self.stderr_lines.append(s)
            if "Starting emulation" in s:
                self._running.set()
            if "There was an error executing command" in s or "Error E" in s:
                print(s, file=sys.stderr)
            if "terminating on signal" in s:
                continue
            if self.backend == "renode" and not self.echo and (
                    "[INFO]" in s or "[DEBUG]" in s or raw.startswith(("Renode,", "(monitor)", "Renode is quitting"))
                    or (raw != s and not s.startswith("[eac]"))
                    or "collapse-repeated-log-entries" in s or not s.strip()):
                continue
            if self.echo or not s.startswith("[eac]"):
                print(s, file=sys.stderr)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        for u in self.uarts.values():
            u.close()
        if getattr(self, "bridge", None):
            self.bridge.close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


def which_gdb():
    for g in ("gdb-multiarch", "arm-none-eabi-gdb", "aarch64-none-elf-gdb", "gdb"):
        if shutil.which(g):
            return g
    return "gdb-multiarch"
