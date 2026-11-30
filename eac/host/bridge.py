"""Bridge server: answers the emulator's bus transactions with Python devices.

The emulator connects to this TCP server (chardev id "eac") and sends
one JSON object per line; we reply with one JSON line.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading

from .devices import EMMC, GPIOPort, I2CDevice, SPIDevice


class Bridge:
    def __init__(self, devices: dict | None = None, log=None):
        """devices maps peripheral name -> device(s):
             "I2C0": [I2CEeprom(0x50), ...]   (or a single I2CDevice)
             "SPI0": SPINorFlash()             (or {cs: device})
             "MMC0": EMMC("emmc.img")
             "GPIO0": GPIOPort()
        """
        self.devices = {}
        for bus, d in (devices or {}).items():
            self.add(bus, d)
        self.log = log
        self._i2c_cur = {}
        # `eac test --record`: device transactions go to the same JSON-lines
        # file the emulator records register accesses to (input of eac cosim)
        rp = os.environ.get("EAC_TRACE_FILE")
        self.rec = open(rp, "a", buffering=1) if rp else None
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.error = None
        self.hosts = {}            # peripheral name -> HostPeripheral
        self._thr = threading.Thread(target=self._serve, daemon=True)
        self._thr.start()
        # host -> emulator events (a host model changed its interrupt lines)
        self._async_conn = None
        self._async_cv = threading.Condition()
        self.asock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.asock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.asock.bind(("127.0.0.1", 0))
        self.asock.listen(1)
        self.async_port = self.asock.getsockname()[1]
        threading.Thread(target=self._accept_async, daemon=True).start()

    def _accept_async(self):
        try:
            conn, _ = self.asock.accept()
        except OSError:
            return
        with self._async_cv:
            self._async_conn = conn
            self._async_cv.notify_all()

    def notify(self, bus):
        """Ask the emulator to re-read host model `bus`'s interrupt lines."""
        with self._async_cv:
            if self._async_conn is None:
                self._async_cv.wait(5)
            if self._async_conn is None:
                return
            try:
                self._async_conn.sendall(json.dumps({"bus": bus, "op": "poll"}).encode() + b"\n")
            except OSError:
                pass

    def add(self, bus, d):
        if isinstance(d, I2CDevice):
            d = [d]
        if isinstance(d, list):
            d = {dev.addr: dev for dev in d}
        self.devices[bus] = d

    # ------------------------------------------------------------ server
    def _serve(self):
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return
        buf = b""
        while True:
            try:
                chunk = conn.recv(65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    req = json.loads(line)
                    rep = self.handle(req)
                except Exception as e:          # keep the emulator running
                    self.error = e
                    print(f"[bridge] error handling {line[:200]!r}: {e!r}", file=sys.stderr)
                    rep = {"error": True}
                if self.log:
                    self.log(req, rep)
                conn.sendall(json.dumps(rep).encode() + b"\n")
        conn.close()

    def close(self):
        if self.rec:
            self.rec.close()
            self.rec = None
        for s in (self.sock, self.asock, self._async_conn):
            try:
                s and s.close()
            except OSError:
                pass

    # ------------------------------------------------------------ dispatch
    def handle(self, req):
        resp = self._handle(req)
        if self.rec and req.get("op") in self.RECORDED:
            ev = {k: v for k, v in req.items() if k not in ("bus", "op")}
            ev.update({"t": "b", "p": req.get("bus"), "op": req["op"], "r": resp})
            self.rec.write(json.dumps(ev, separators=(",", ":")) + "\n")
        return resp

    # bus transactions with external devices (what the RTL pins must show)
    RECORDED = {"start", "write", "read", "stop", "cs", "xfer", "cmd", "write_data"}

    def _handle(self, req):
        bus, op = req.get("bus"), req.get("op")
        host = self.hosts.get(bus)
        if host is not None:
            if op == "rd":
                v = host.bridge_read(req["off"], req.get("size", 4))
                return {"value": v, "irq": host.bridge_irq()}
            if op == "wr":
                host.bridge_write(req["off"], req["value"], req.get("size", 4))
                return {"irq": host.bridge_irq()}
            if op == "irq":
                return {"irq": host.bridge_irq()}
        dev = self.devices.get(bus)
        if op in ("start", "write", "read", "stop"):
            return self._i2c(bus, dev or {}, op, req)
        if op in ("cs", "xfer"):
            spi = dev.get(0) if isinstance(dev, dict) else dev
            if not isinstance(spi, SPIDevice):
                return {"data": 0xFF}
            if op == "cs":
                spi.on_cs(bool(req["value"]))
                return {}
            return {"data": spi.on_xfer(req["data"]) & 0xFF}
        if op in ("cmd", "write_data"):
            if not isinstance(dev, EMMC):
                return {"error": True}
            if op == "cmd":
                return dev.command(req["index"], req["arg"])
            return dev.write_data(bytes.fromhex(req["data"]))
        if op in ("out", "read_in"):
            if not isinstance(dev, GPIOPort):
                return {"value": 0}
            if op == "out":
                dev.on_out(req["value"])
                return {}
            dev.sampled()
            return {"value": dev.inputs}
        return {"error": True}

    def _i2c(self, bus, devs, op, req):
        if op == "start":
            d = devs.get(req["addr"])
            self._i2c_cur[bus] = d
            if d is None:
                return {"ack": False}
            d.on_start(bool(req.get("read")))
            return {"ack": True}
        d = self._i2c_cur.get(bus)
        if op == "write":
            return {"ack": bool(d and d.on_write(req["data"] & 0xFF))}
        if op == "read":
            return {"data": (d.on_read() if d else 0xFF) & 0xFF}
        if d:
            d.on_stop()
        self._i2c_cur[bus] = None
        return {}
