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

CONFIG = os.path.expanduser(os.environ.get("CHIPEMU_HOME", "~/.chipemu")) + "/config.json"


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
    q = os.environ.get("CHIPEMU_QEMU") or load_config().get("qemu")
    if q and os.path.exists(q):
        return q
    raise RuntimeError("QEMU with the chipemu machine not found. Run `chipemu setup-qemu` "
                       "or set CHIPEMU_QEMU to its qemu-system-aarch64.")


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

    def __init__(self, name, echo=False):
        self.name = name
        self.echo = echo
        self.buf = bytearray()
        self.pos = 0
        self._cv = threading.Condition()
        self._srv = socket.socket()
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self.conn = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            self.conn, _ = self._srv.accept()
        except OSError:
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
        for _ in range(100):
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
                 echo=False, extra_args=(), qemu=None, load="flash"):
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
        self.proc = None
        self.uarts = {}

    @property
    def uart(self):
        return next(iter(self.uarts.values()))

    def command_line(self):
        emu, jpath, _ = prepare(self.chip_yaml, self.build_dir)
        self.emu = emu
        bdir = os.path.dirname(jpath)
        qemu = self.qemu or find_qemu()
        args = [qemu, "-M", f"chipemu,spec={jpath}", "-display", "none",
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
        args += ["-chardev", f"socket,id=chipemu,host=127.0.0.1,port={self.bridge.port}",
                 "-chardev", f"socket,id=chipemu-async,host=127.0.0.1,port={self.bridge.async_port}"]
        # peripherals modelled in Python on the PC (model: host)
        from . import models
        self.host_ctx = models.HostContext(self.devices, self.bridge.notify)
        proj = os.path.dirname(os.path.abspath(self.chip_yaml))
        for p in emu["peripherals"]:
            if p["model"] == "host":
                hm = models.create(p, self.host_ctx, project_dir=os.getcwd() or proj)
                self.host_ctx.hosts[p["name"]] = hm
                self.bridge.hosts[p["name"]] = hm
        self.hosts = self.host_ctx.hosts

        img = self.flash_image
        if self.firmware and self.load == "flash":
            img = os.path.join(bdir, "flash.img")
            fl, placed, skipped = image.build(emu, self.firmware, img)
            if skipped:
                print(f"[chipemu] note: {len(skipped)} segment(s) outside {fl['name']} not "
                      "downloaded: " + ", ".join(f"0x{a:x}+{n}" for a, n in skipped),
                      file=sys.stderr)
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
        if self.trace:
            env["CHIPEMU_TRACE"] = "1"
        self.stderr_lines = []
        self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=env)
        threading.Thread(target=self._pump, daemon=True).start()
        return self

    def _pump(self):
        for ln in self.proc.stdout:
            s = ln.decode("utf-8", "replace").rstrip()
            self.stderr_lines.append(s)
            if "terminating on signal" in s:
                continue
            if self.echo or not s.startswith("[chipemu]"):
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
