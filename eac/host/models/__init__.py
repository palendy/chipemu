"""Peripheral models that run on the PC ("model: host" in chip.yaml).

Most blocks are described by a built-in behaviour model plus role bindings
and run inside QEMU. Some vendor IP has behaviour roles cannot express (an
event-driven I2C state machine, an EXTI controller fed by PC button
presses). For those, every register access is forwarded over the bridge to
a Python object here. QEMU is not rebuilt; the register map still comes
from the chip description (single source of truth).

Write a model by subclassing HostPeripheral and registering it:

    @register("my_ip")
    class MyIp(HostPeripheral):
        def on_write(self, name, value, old): ...
        def on_read(self, name): ...          # return a value to override
        def irq_lines(self): return 0         # bit i = interrupt line i

Reach the board devices with self.bus("start", addr=0x50, read=False),
self.bus("write", data=b), self.bus("read"), self.bus("stop"), self.bus("xfer",
data=b): the same transactions the built-in models make, so `eac test --record`
records them and `eac cosim` checks them on the RTL pins.

A project can also name its own class: host_model: "board_models:MyIp"
(module importable from the project directory).
"""
from __future__ import annotations

import importlib
import os
import threading

REGISTRY = {}


def register(name):
    def deco(cls):
        REGISTRY[name] = cls
        cls.model_name = name
        return cls
    return deco


class HostPeripheral:
    """Register file built from the chip description, plus hooks."""

    def __init__(self, desc: dict, ctx: "HostContext"):
        self.name = desc["name"]
        self.desc = desc
        self.ctx = ctx
        self.params = desc.get("host_params") or {}
        self.lock = threading.RLock()
        self.regs = {}            # name -> value
        self.meta = {}            # name -> spec register dict
        self.by_off = {}          # offset -> name
        for r in desc.get("regs") or []:
            self.meta[r["name"]] = r
            self.by_off[r["offset"]] = r["name"]
        self.reset()

    # ---- helpers for subclasses
    def reset(self):
        for n, r in self.meta.items():
            self.regs[n] = r["reset"]

    def notify(self):
        """Tell the emulator that irq_lines() changed outside a register access."""
        self.ctx.notify(self.name)

    def bus(self, op, **kw):
        """One transaction with this block's board devices, exactly as a
        built-in model does it (and recorded by `eac test --record`):
        I2C start(addr=, read=) / write(data=) / read() / stop(); SPI cs(value=) /
        xfer(data=). Returns the device's response dict ({"ack": ..}, {"data": ..})."""
        return self.ctx.bus(dict(kw, bus=self.name, op=op))

    def irq_lines(self) -> int:
        return 0

    def on_read(self, name):
        return None

    def on_write(self, name, value, old):
        pass

    def store(self, name, value):
        """Default write semantics from the spec: wmask, w1c, w0c, trigger."""
        r = self.meta[name]
        old = self.regs[name]
        if r.get("flags", 0) & 1:          # read-only register
            return
        v = (old & ~r["wmask"]) | (value & r["wmask"])
        v &= ~(value & r.get("w1c", 0))
        v &= ~(~value & r.get("w0c", 0))
        self.regs[name] = v

    # ---- bridge entry points
    def bridge_read(self, off, size):
        with self.lock:
            name = self.by_off.get(off & ~3)
            if name is None:
                self.ctx.unmodelled(self.name, "R", off)
                return 0
            v = self.on_read(name)
            if v is None:
                v = self.regs[name]
            if self.meta[name].get("flags", 0) & 2:   # write-only reads as zero
                v = 0
            v = (v >> ((off & 3) * 8)) & ((1 << (8 * size)) - 1)
            return v

    def bridge_write(self, off, value, size):
        with self.lock:
            name = self.by_off.get(off & ~3)
            if name is None:
                self.ctx.unmodelled(self.name, "W", off)
                return
            shift = (off & 3) * 8
            mask = ((1 << (8 * size)) - 1) << shift
            old = self.regs[name]
            full = (old & ~mask) | ((value << shift) & mask)
            if size < 4:
                # bytes outside the access must not act as 0-writes on w0c bits
                full |= ~mask & self.meta[name].get("w0c", 0)
                full &= ~(~mask & self.meta[name].get("w1c", 0))
            self.on_write(name, full, old)

    def bridge_irq(self):
        with self.lock:
            return self.irq_lines()


@register("registers")
class Registers(HostPeripheral):
    """Plain register file on the PC (lets other host models read it)."""

    def on_write(self, name, value, old):
        self.store(name, value)


class HostContext:
    """What a host model can reach: the other host models, the board devices,
    and the emulator (to raise interrupts on its own)."""

    def __init__(self, devices, notify, log=None, bus=None):
        self.devices = devices or {}
        self.hosts = {}
        self._notify = notify
        self._bus = bus
        self.log = log
        self.unmodelled_hits = []

    def notify(self, name):
        self._notify(name)

    def bus(self, req):
        if self._bus is None:
            raise RuntimeError("no bridge: host models reach board devices only inside an Emulator")
        return self._bus(req)

    def unmodelled(self, periph, rw, off):
        self.unmodelled_hits.append((periph, rw, off))
        print(f"[eac] {periph} {rw} +0x{off:03x} ?? (unmodelled in host model)")


def create(desc, ctx, project_dir=None, chip_dir=None):
    """host_model "module:Class" is imported from the firmware project directory, then the
    chip's directory and its models/ and ip/ folders (a chip's models travel with the chip)."""
    name = desc["host_model"]
    if ":" in name:
        mod, cls = name.split(":", 1)
        import sys
        dirs = [project_dir] + ([os.path.join(chip_dir, d) for d in ("", "models", "ip")] if chip_dir else [])
        for d in reversed([os.path.normpath(d) for d in dirs if d and os.path.isdir(d)]):
            if d not in sys.path:
                sys.path.insert(0, d)
        try:
            klass = getattr(importlib.import_module(mod), cls)
        except ModuleNotFoundError as e:
            if e.name != mod:
                raise
            raise ModuleNotFoundError(
                f"host_model {name!r} of {desc['name']}: no module {mod!r} in "
                + ", ".join(d for d in dirs if d) + " (put " + mod + ".py next to chip.yaml or in its models/)",
                name=mod) from None
    else:
        if name not in REGISTRY:
            importlib.import_module(".stm32", __name__)
        if name not in REGISTRY:
            raise KeyError(f"unknown host_model {name!r}; known: {', '.join(sorted(REGISTRY))}")
        klass = REGISTRY[name]
    return klass(desc, ctx)
