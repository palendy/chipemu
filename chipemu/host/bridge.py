"""Bridge server: answers the emulator's bus transactions with Python devices.

The emulator connects to this TCP server (chardev id "chipemu") and sends
one JSON object per line; we reply with one JSON line.
"""
from __future__ import annotations

import json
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
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.error = None
        self._thr = threading.Thread(target=self._serve, daemon=True)
        self._thr.start()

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
        try:
            self.sock.close()
        except OSError:
            pass

    # ------------------------------------------------------------ dispatch
    def handle(self, req):
        bus, op = req.get("bus"), req.get("op")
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
