"""cocotb test: replay one `eac test --record` recording into the RTL.

Run by `eac cosim` (eac/cosim/__init__.py); configuration comes from
the JSON file named by $EAC_COSIM.
"""
from __future__ import annotations

import collections
import json
import os
import re

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Edge, FallingEdge, First, ReadOnly, RisingEdge, Timer

ACC_RO, ACC_WO = 1, 2
DEBUG = bool(os.environ.get("EAC_COSIM_DEBUG"))


# ---------------------------------------------------------------- signals
def _handle(dut, ref):
    m = re.fullmatch(r"\s*([A-Za-z_][\w.]*)\s*(?:\[(\d+)\])?\s*", str(ref))
    if not m:
        raise ValueError(f"bad RTL signal reference {ref!r}")
    h = dut
    for part in m.group(1).split("."):
        h = getattr(h, part)
    return h, (int(m.group(2)) if m.group(2) is not None else None)


def _val(h, bit=None):
    v = h.value
    try:
        n = v.integer
    except ValueError:
        n = int(v.binstr.lower().replace("x", "0").replace("z", "0") or "0", 2)
    return (n >> bit) & 1 if bit is not None else n


class Sig:
    def __init__(self, dut, ref):
        self.ref = ref
        self.h, self.bit = _handle(dut, ref)

    @property
    def v(self):
        return _val(self.h, self.bit)

    def set(self, value):
        if self.bit is None:
            self.h.value = int(value) & ((1 << len(self.h)) - 1)
        else:
            cur = _val(self.h)
            self.h.value = (cur & ~(1 << self.bit)) | ((int(value) & 1) << self.bit)


# ---------------------------------------------------------------- report
class Report:
    def __init__(self, conf, trace):
        self.d = {"verdict": "MATCH", "top": conf["rtl"]["top"],
                  "simulator": os.environ.get("SIM", "icarus"), "trace": trace,
                  "stats": {"reads": 0, "reads_exact": 0, "reads_waited": 0, "reads_skipped": 0,
                            "writes": 0},
                  "mismatches": [], "repeats": {}, "waits": {}, "timing": {}, "notes": []}

    def count(self, kind, ok):
        s = self.d["stats"].setdefault(kind, {"ok": 0, "total": 0})
        s["total"] += 1
        s["ok"] += int(bool(ok))

    def mismatch(self, n, event, what, emu="", rtl="", note=""):
        self.d["verdict"] = "DIFF"
        self.d["mismatches"].append({"n": n, "event": event, "what": what, "emu": emu,
                                     "rtl": rtl, "note": note})

    def note(self, s):
        if s not in self.d["notes"]:
            self.d["notes"].append(s)


# ---------------------------------------------------------------- pin models
class UartPins:
    """Decodes the RTL's TX pin and drives its RX pin."""

    def __init__(self, dut, name, pins, clk_hz, rep):
        self.name, self.rep = name, rep
        self.tx = Sig(dut, pins["tx"]) if pins.get("tx") else None
        self.rx = Sig(dut, pins["rx"]) if pins.get("rx") else None
        self.clk_hz = clk_hz
        self.baud = pins.get("baud")
        self.divisor = None
        self.got = bytearray()
        if self.rx:
            self.rx.set(1)

    @property
    def bit_ns(self):
        if self.divisor:
            return 16 * self.divisor * 1e9 / self.clk_hz
        if self.baud:
            return 1e9 / self.baud
        return None

    async def monitor(self):
        if not self.tx:
            return
        while True:
            await FallingEdge(self.tx.h)
            bn = self.bit_ns
            if not bn:
                continue
            await Timer(round(bn * 1.5), "ns")
            b = 0
            for i in range(8):
                b |= self.tx.v << i
                if i < 7:
                    await Timer(round(bn), "ns")
            await Timer(round(bn), "ns")
            if not self.tx.v:
                self.rep.note(f"{self.name}: framing error on a TX byte (stop bit low)")
            self.got.append(b)

    async def send(self, byte):
        bn = round(self.bit_ns or 8680)
        self.rx.set(0)
        await Timer(bn, "ns")
        for i in range(8):
            self.rx.set((byte >> i) & 1)
            await Timer(bn, "ns")
        self.rx.set(1)
        await Timer(bn * 2, "ns")


class I2CSlave:
    """Bit-level I2C slave on the RTL master's pins. It answers with exactly
    the ACKs and data the emulator's board devices gave, and checks that the
    RTL puts the same addresses and bytes on the wire."""

    def __init__(self, dut, name, pins, events, rep):
        self.name, self.rep, self.q = name, rep, events
        g = lambda k: Sig(dut, pins[k]) if pins.get(k) else None
        self.scl_o, self.sda_o = g("scl_o"), g("sda_o")
        self.scl_oen, self.sda_oen = g("scl_oen"), g("sda_oen")
        self.scl_oe, self.sda_oe = g("scl_oe"), g("sda_oe")
        self.scl_i, self.sda_i = g("scl_i"), g("sda_i")
        self.drive_sda = 1             # 0 = slave pulls SDA low
        self.scl = self.sda = 1
        self.state, self.bits, self.byte, self.rw, self.ackd = "idle", 0, 0, 0, True
        self.n = 0

    def _master(self, o, oen, oe):
        if oen is not None:
            return 1 if oen.v else (o.v if o else 0)
        if oe is not None:
            return (o.v if o else 0) if oe.v else 1
        return o.v if o else 1

    def _lines(self):
        scl = self._master(self.scl_o, self.scl_oen, self.scl_oe)
        sda = self._master(self.sda_o, self.sda_oen, self.sda_oe) & self.drive_sda
        self.scl_i and self.scl_i.set(scl)
        self.sda_i and self.sda_i.set(sda)
        return scl, sda

    def _pop(self, op):
        self.n += 1
        if not self.q or self.q[0]["op"] != op:
            have = self.q[0]["op"] if self.q else "nothing"
            self.rep.mismatch(self.n, f"{self.name} bus", f"RTL did {op}",
                              emu=f"emulator next did {have}", note="I2C sequence differs")
            if self.q and op == "stop":
                # resynchronise at a STOP: drop the emulator's ops up to its next stop
                while self.q and self.q[0]["op"] != "stop":
                    self.q.popleft()
                if self.q:
                    return self.q.popleft()
            return None
        return self.q.popleft()

    def _set_sda(self, drive):
        self.drive_sda = drive
        self.scl, self.sda = self._lines()

    def _load_read_byte(self):
        ev = self._pop("read")
        self.byte = (ev or {}).get("r", {}).get("data", 0xFF) & 0xFF
        self.rep.count("i2c", ev is not None)
        self.bits = 0
        self._set_sda((self.byte >> 7) & 1)

    async def run(self):
        sigs = [s.h for s in (self.scl_o, self.sda_o, self.scl_oen, self.sda_oen, self.scl_oe,
                              self.sda_oe) if s is not None]
        self.scl, self.sda = self._lines()
        while True:
            await First(*[Edge(h) for h in sigs])
            scl, sda = self._lines()
            ps, pd = self.scl, self.sda
            self.scl, self.sda = scl, sda
            if DEBUG and (scl, sda) != (ps, pd):
                cocotb.log.info("i2c %s scl %d sda %d state %s bits %d", self.name, scl, sda,
                                self.state, self.bits)
            if scl and ps and sda != pd:
                if not sda:                                  # START / repeated START
                    self.state, self.bits, self.byte = "addr", 0, 0
                    self.drive_sda = 1
                elif self.state == "idle" or (self.state == "addr" and self.bits == 0):
                    # line settling, or START then STOP with no bit clocked
                    # (OpenCores pulses SDA once before its first START):
                    # nothing reaches a device
                    self.state = "idle"
                else:                                        # STOP
                    ev = self._pop("stop")
                    self.rep.count("i2c", ev is not None)
                    self.state = "idle"
                    self._set_sda(1)
                continue
            if scl and not ps:                               # SCL rising: sample
                if self.state in ("addr", "wdata"):
                    self.byte = ((self.byte << 1) | sda) & 0x1FF
                    self.bits += 1
                elif self.state == "rdata":
                    self.bits += 1
                elif self.state == "mack":
                    self.ackd = sda == 0
            elif ps and not scl:                             # SCL falling: drive
                if self.state in ("addr", "wdata") and self.bits == 8:
                    b = self.byte & 0xFF
                    if self.state == "addr":
                        ev = self._pop("start")
                        ok = ev is not None and ev.get("addr") == b >> 1 and bool(ev.get("read")) == bool(b & 1)
                        if ev is not None and not ok:
                            self.rep.mismatch(self.n, f"{self.name} bus", "address byte",
                                              emu=f"0x{ev.get('addr', 0):02x} {'R' if ev.get('read') else 'W'}",
                                              rtl=f"0x{b >> 1:02x} {'R' if b & 1 else 'W'}")
                        self.rw = b & 1
                    else:
                        ev = self._pop("write")
                        ok = ev is not None and (ev.get("data", -1) & 0xFF) == b
                        if ev is not None and not ok:
                            self.rep.mismatch(self.n, f"{self.name} bus", "data byte written",
                                              emu=f"0x{ev.get('data', 0):02x}", rtl=f"0x{b:02x}")
                    self.rep.count("i2c", ok)
                    self.ackd = bool((ev or {}).get("r", {}).get("ack", False))
                    self.state = "ack_out"
                    self._set_sda(0 if self.ackd else 1)
                elif self.state == "ack_out":
                    self._set_sda(1)
                    if not self.ackd:
                        self.state = "nacked"
                    elif self.rw:
                        self.state = "rdata"
                        self._load_read_byte()
                    else:
                        self.state, self.bits, self.byte = "wdata", 0, 0
                elif self.state == "rdata":
                    if self.bits < 8:
                        self._set_sda((self.byte >> (7 - self.bits)) & 1)
                    else:
                        self._set_sda(1)
                        self.state = "mack"
                elif self.state == "mack":
                    if self.ackd:
                        self.state = "rdata"
                        self._load_read_byte()
                    else:
                        self.state = "nacked"


class SpiSlave:
    """Bit-level SPI slave: drives MISO with the bytes the emulator's device
    returned and checks MOSI against the bytes the firmware sent."""

    def __init__(self, dut, name, pins, events, rep):
        self.name, self.rep, self.q = name, rep, events
        self.sck, self.mosi, self.miso = Sig(dut, pins["sck"]), Sig(dut, pins["mosi"]), Sig(dut, pins["miso"])
        mode = int(pins.get("mode", 0))
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.bits, self.byte, self.out = 0, 0, 0xFF
        self.n = 0
        self._preload()

    def _peek(self):
        while self.q and self.q[0]["op"] != "xfer":
            self.q.popleft()                # cs events: framing comes from the bytes
        return self.q[0] if self.q else None

    def _preload(self):
        ev = self._peek()
        self.out = (ev or {}).get("r", {}).get("data", 0xFF) & 0xFF
        self.miso.set((self.out >> 7) & 1)

    async def run(self):
        sample_rising = (self.cpol ^ self.cpha) == 0
        prev = self.sck.v
        while True:
            await Edge(self.sck.h)
            s = self.sck.v
            if s == prev:
                continue
            prev = s
            rising = s == 1
            if rising == sample_rising:                       # sample MOSI
                self.byte = ((self.byte << 1) | self.mosi.v) & 0xFF
                self.bits += 1
                if self.bits == 8:
                    self.n += 1
                    ev = self._peek()
                    if ev is None:
                        self.rep.mismatch(self.n, f"{self.name} bus", "RTL clocked a byte",
                                          rtl=f"0x{self.byte:02x}", emu="no more SPI bytes")
                        self.rep.count("spi", False)
                    else:
                        self.q.popleft()
                        ok = (ev.get("data", -1) & 0xFF) == self.byte
                        if not ok:
                            self.rep.mismatch(self.n, f"{self.name} bus", "MOSI byte",
                                              emu=f"0x{ev.get('data', 0):02x}", rtl=f"0x{self.byte:02x}")
                        self.rep.count("spi", ok)
                    self.bits, self.byte = 0, 0
            else:                                             # shift MISO
                if self.bits == 0:
                    self._preload()
                else:
                    self.miso.set((self.out >> (7 - self.bits)) & 1)


# ---------------------------------------------------------------- the test
class Periph:
    def __init__(self, p):
        self.p = p
        self.name, self.model, self.base = p["name"], p["model"], p["base"]
        self.regs = p.get("regs") or []
        self.bind = p.get("bind") or {}
        self.shift = p.get("reg_shift", 0)
        self.dlab = False

    def reg_name(self, off, write):
        if self.model == "ns16550":
            n = off >> self.shift
            if self.dlab and n < 2:
                return "DLM" if n else "DLL"
            return (["THR", "IER", "FCR", "LCR", "MCR", "LSR", "MSR", "SCR"] if write else
                    ["RBR", "IER", "IIR", "LCR", "MCR", "LSR", "MSR", "SCR"])[n & 7]
        cands = [r for r in self.regs if r["offset"] == off & ~3]
        for r in cands:
            if not (r["flags"] & (ACC_RO if write else ACC_WO)):
                return r["name"]
        return cands[0]["name"] if cands else f"+0x{off:x}"

    def role_off(self, role):
        b = self.bind.get(role)
        if not b:
            return None, 0
        return self.regs[b[0] - 1]["offset"], b[1]


@cocotb.test()
async def replay(dut):
    with open(os.environ["EAC_COSIM"]) as f:
        conf = json.load(f)
    rtl = conf["rtl"]
    with open(conf["emu_json"]) as f:
        emu = json.load(f)
    with open(conf["trace"]) as f:
        events = [json.loads(ln) for ln in f if ln.strip()]
    rep = Report(conf, conf["trace"])
    budget = int(conf["budget"])
    periphs = {p["name"]: Periph(p) for p in emu["peripherals"]}
    ignore = {}
    for item in rtl.get("ignore") or []:
        k, _, m = str(item).partition(":")
        ignore[k.strip()] = int(m, 0) if m else 0xFFFFFFFF
    no_retry = set(rtl.get("no_retry") or [])

    # clock, ties, resets
    clk = Sig(dut, rtl["clock"]["port"])
    hz = int(rtl["clock"].get("hz", emu["cpu"]["clock_hz"]))
    period_ps = round(1e12 / hz)
    if conf.get("hdl_clock"):
        # eac_clkgen forces the clock port; Icarus reports value changes
        # on the generator's own reg, so wait on that one.
        from cocotb import simulator
        from cocotb.handle import SimHandle
        clk = Sig(SimHandle(simulator.get_root_handle("eac_clkgen")), "c")
    else:
        cocotb.start_soon(Clock(clk.h, period_ps, units="ps").start())
    for port, v in (rtl.get("tie") or {}).items():
        Sig(dut, port).set(int(v))
    resets = {Sig(dut, k): int(v) for k, v in (rtl.get("resets") or {}).items()}

    # bus
    bus = rtl["bus"]
    proto = bus.get("protocol", "wishbone")
    ports = bus.get("ports") or {}
    bus_base = int(bus.get("base", 0))
    if proto == "wishbone":
        names = {k: ports.get(k, f"wb_{k}") for k in ("adr", "dat_w", "dat_r", "sel", "we", "cyc", "stb", "ack")}
    else:
        names = {k: ports.get(k, k) for k in ("paddr", "psel", "penable", "pwrite", "pwdata", "prdata", "pready", "pstrb")}
    B = {}
    for k, n in names.items():
        try:
            B[k] = Sig(dut, n)
        except AttributeError:
            if k in ("sel", "pready", "pstrb"):
                continue
            raise
    for k in ("cyc", "stb", "we", "psel", "penable", "pwrite"):
        if k in B:
            B[k].set(0)

    async def access(write, addr, value=0, size=4):
        off = addr - bus_base
        lane = off & 3
        mask = 0xFFFFFFFF if size == 4 else (1 << (8 * size)) - 1
        sel = 0xF if size == 4 else (((1 << size) - 1) << lane)
        await FallingEdge(clk.h)
        # Signals change at the falling edge. A slave's ACK/PREADY is sampled
        # in the middle of the cycle; the transfer completes at the next
        # rising edge (where e.g. OpenCores cores register the write), and
        # the master lets go at the falling edge after it.
        if proto == "wishbone":
            B["adr"].set(off)
            B["we"].set(int(write))
            "sel" in B and B["sel"].set(sel)
            if write:
                B["dat_w"].set((value & mask) << (8 * lane))
            B["cyc"].set(1)
            B["stb"].set(1)
            for _ in range(10000):
                await FallingEdge(clk.h)
                if B["ack"].v:
                    break
            else:
                raise RuntimeError(f"bus: no ack at 0x{addr:08x}")
            data = B["dat_r"].v
            await RisingEdge(clk.h)
            await FallingEdge(clk.h)
            B["cyc"].set(0)
            B["stb"].set(0)
            B["we"].set(0)
        else:
            B["paddr"].set(off)
            B["pwrite"].set(int(write))
            "pstrb" in B and B["pstrb"].set(sel if write else 0)
            if write:
                B["pwdata"].set((value & mask) << (8 * lane))
            B["psel"].set(1)
            await FallingEdge(clk.h)
            B["penable"].set(1)
            for _ in range(10000):
                await FallingEdge(clk.h)
                if "pready" not in B or B["pready"].v:
                    break
            else:
                raise RuntimeError(f"bus: no pready at 0x{addr:08x}")
            data = B["prdata"].v
            await RisingEdge(clk.h)
            await FallingEdge(clk.h)
            B["psel"].set(0)
            B["penable"].set(0)
        return (data >> (8 * lane)) & mask

    # interrupts
    irqs = {}
    for pname, refs in (rtl.get("irqs") or {}).items():
        refs = refs if isinstance(refs, list) else [refs]
        irqs[pname] = [Sig(dut, r) for r in refs]

    # device transactions recorded from the board devices, per bus
    bus_events = collections.defaultdict(collections.deque)
    for e in events:
        if e.get("t") == "b":
            bus_events[e["p"]].append(e)

    # pin models
    uarts, gpios = {}, {}
    pins = rtl.get("pins") or {}
    pin_tasks = []      # started once the RTL is out of reset (pins settle in reset)
    for pname, kinds in pins.items():
        for kind, pp in kinds.items():
            if kind == "uart":
                u = UartPins(dut, pname, pp, hz, rep)
                uarts[pname] = u
                pin_tasks.append(u.monitor)
            elif kind == "i2c":
                pin_tasks.append(I2CSlave(dut, pname, pp, bus_events[pname], rep).run)
            elif kind == "spi":
                pin_tasks.append(SpiSlave(dut, pname, pp, bus_events[pname], rep).run)
            elif kind == "gpio":
                gpios[pname] = {"o": Sig(dut, pp["o"]), "oe": Sig(dut, pp["oe"]) if pp.get("oe") else None,
                                "i": Sig(dut, pp["i"]) if pp.get("i") else None, "board": 0}

    def gpio_drive(g):
        if g["i"] is None:
            return
        o = g["o"].v
        oe = g["oe"].v if g["oe"] else 0
        g["i"].set((o & oe) | (g["board"] & ~oe))

    async def gpio_loop(g):
        hs = [g["o"].h] + ([g["oe"].h] if g["oe"] else [])
        while True:
            gpio_drive(g)
            await First(*[Edge(h) for h in hs])

    for g in gpios.values():
        cocotb.start_soon(gpio_loop(g))

    # UART RX bytes and TX bytes the firmware handled on the emulator
    rx_plan = collections.defaultdict(list)
    tx_expect = collections.defaultdict(bytearray)
    for pn, p in periphs.items():
        p.dlab = False
    for e in events:
        if e.get("t") not in ("r", "w") or e["p"] not in periphs:
            continue
        p = periphs[e["p"]]
        if p.model == "ns16550":
            n = e["o"] >> p.shift
            if e["t"] == "w" and n == 3:
                p.dlab = bool(e["v"] & 0x80)
            elif n == 0 and not p.dlab and not e.get("g"):
                (rx_plan[p.name].append(e["v"] & 0xFF) if e["t"] == "r"
                 else tx_expect[p.name].append(e["v"] & 0xFF))
        elif p.model == "uart":
            for role, store in (("rx_data", "r"), ("tx_data", "w")):
                ro, rm = p.role_off(role)
                if ro is not None and e["t"] == store and (e["o"] & ~3) == ro and not e.get("g"):
                    b = ((e["v"] << (8 * (e["o"] & 3))) & rm) >> ((rm & -rm).bit_length() - 1)
                    (rx_plan if store == "r" else tx_expect)[p.name].append(b & 0xFF)
    for p in periphs.values():
        p.dlab = False
    rx_sent = collections.Counter()
    rx_read = collections.Counter()

    async def ensure_rx(pname):
        u = uarts.get(pname)
        if not u or not u.rx:
            return
        if rx_sent[pname] <= rx_read[pname] and rx_sent[pname] < len(rx_plan[pname]):
            await u.send(rx_plan[pname][rx_sent[pname]])
            rep.count("uart_rx", True)
            rx_sent[pname] += 1

    async def reset():
        for s, act in resets.items():
            s.set(act)
        await ClockCycles(clk.h, 10)
        for s, act in resets.items():
            s.set(1 - act)
        await ClockCycles(clk.h, 10)
        while pin_tasks:
            cocotb.start_soon(pin_tasks.pop(0)())

    # polling loops: a read that repeats the previous event's address and
    # value is the firmware spinning; on the RTL only the reads where the
    # value changes (and the read that ends the loop) are done and compared.
    def side_effect_reg(e):
        p = periphs.get(e.get("p"))
        if p is None:
            return True
        if f"{p.name}.{p.reg_name(e['o'], False)}" in no_retry:
            return True
        if p.model == "ns16550":
            return (e["o"] >> p.shift) in (0, 2)
        if p.model in ("uart", "spi") and p.role_off("rx_data")[0] == (e["o"] & ~3):
            return True
        return False

    repeat = [False] * len(events)
    for i in range(1, len(events)):
        a, b = events[i - 1], events[i]
        if (a.get("t") == b.get("t") == "r" and a["p"] == b["p"] and a["o"] == b["o"]
                and a["n"] == b["n"] and a["v"] == b["v"] and not side_effect_reg(b)):
            repeat[i] = True
    rep.d["stats"]["reads_polled"] = sum(repeat)
    log = cocotb.log
    debug = bool(os.environ.get("EAC_COSIM_DEBUG"))
    log.info("replaying %d events (%d polling re-reads folded)", len(events), sum(repeat))

    # ------------------------------------------------------------ replay
    waits = rep.d["waits"]
    known = {}
    raise_times = collections.defaultdict(list)
    started = False
    sysreset_at = None
    for n, e in enumerate(events):
        if n % 500 == 0 or debug:
            log.info("event %d/%d, %d mismatches %s", n, len(events), len(rep.d["mismatches"]),
                     json.dumps(e) if debug else "")
        if repeat[n]:
            continue
        t = e.get("t")
        if t == "start":
            if started:
                rep.note("the recording has several power-ons; the RTL was reset for each")
            await reset()
            started = True
            continue
        if not started:
            await reset()
            started = True
        if t == "b":
            continue
        if t == "x":
            # the firmware asked for a system reset; the RTL must reset itself here
            sysreset_at = n
            rep.note(f"the recording has a system reset requested through {e.get('p')} (event {n}). "
                     "The RTL resets itself only if the simulation top contains the chip's reset "
                     "generator; when rtl.top takes the reset as an input, give cosim a wrapper top "
                     "that adds it (docs/guide/07-check-against-rtl.md, software reset)")
            continue
        p = periphs.get(e.get("p"))
        if t == "w":
            rep.d["stats"]["writes"] += 1
            if p is not None and p.model == "ns16550" and e["o"] >> p.shift == 3:
                p.dlab = bool(e["v"] & 0x80)
            await access(True, p.base + e["o"], e["v"], e["n"])
            if p is not None and p.model == "ns16550" and p.name in uarts:
                nreg = e["o"] >> p.shift
                if p.dlab and nreg in (0, 1):
                    u = uarts[p.name]
                    lo = e["v"] & 0xFF if nreg == 0 else (u.divisor or 0) & 0xFF
                    hi = e["v"] & 0xFF if nreg == 1 else ((u.divisor or 0) >> 8) & 0xFF
                    u.divisor = (hi << 8) | lo
            continue
        if t == "r":
            rep.d["stats"]["reads"] += 1
            name = p.reg_name(e["o"], False)
            key = f"{p.name}.{name}"
            # board inputs the emulator saw
            if p.model == "gpio" and p.name in gpios:
                io, im = p.role_off("in")
                if io is not None and (e["o"] & ~3) == io:
                    g = gpios[p.name]
                    g["board"] = e["v"] & im
                    gpio_drive(g)
                    await ClockCycles(clk.h, 4)
            # UART receive: put the byte on the RX pin before the firmware sees it
            side_effect = key in no_retry
            if p.model == "ns16550":
                nreg = e["o"] >> p.shift
                if nreg == 5 and e["v"] & 1:
                    await ensure_rx(p.name)
                if nreg == 0 and not p.dlab:
                    await ensure_rx(p.name)
                    side_effect = True
                if nreg == 2:
                    side_effect = True
            elif p.model == "uart":
                vo, vm = p.role_off("rx_valid")
                if vo is not None and (e["o"] & ~3) == vo:
                    await ensure_rx(p.name)
                do, dm = p.role_off("rx_data")
                if do is not None and (e["o"] & ~3) == do:
                    await ensure_rx(p.name)
                    side_effect = True
            if p.model in ("spi",) and p.role_off("rx_data")[0] == (e["o"] & ~3):
                side_effect = True
            mask = 0xFFFFFFFF if e["n"] == 4 else (1 << (8 * e["n"])) - 1
            mask &= ~ignore.get(key, 0)
            if p.model == "timer":
                co, cm = p.role_off("count")
                if co is not None and (e["o"] & ~3) == co:
                    mask &= ~(cm >> (8 * (e["o"] & 3)))
            if not mask:
                rep.d["stats"]["reads_skipped"] += 1
                await access(False, p.base + e["o"], 0, e["n"])
                if p.model == "ns16550" and e["o"] >> p.shift == 0 and not p.dlab:
                    rx_read[p.name] += 1
                continue
            v = await access(False, p.base + e["o"], 0, e["n"])
            if p.model == "ns16550" and e["o"] >> p.shift == 0 and not p.dlab:
                rx_read[p.name] += 1
            if p.model == "uart" and p.role_off("rx_data")[0] == (e["o"] & ~3):
                rx_read[p.name] += 1
            if (v ^ e["v"]) & mask == 0:
                rep.d["stats"]["reads_exact"] += 1
                continue
            if side_effect:
                rep.mismatch(n, "read", key, emu=f"0x{e['v']:x}", rtl=f"0x{v:x}",
                             note="read with side effects: compared once")
                continue
            # Wait for the value, ignoring bits already reported as different
            # for this register (a known model gap must not cost a full wait
            # each time, nor stop us waiting for the bits that do settle).
            kb = known.get(key, 0)
            waited, step = 0, 4
            while (v ^ e["v"]) & mask & ~kb and waited < budget:
                await ClockCycles(clk.h, step)
                waited += step
                step = min(step * 2, 512)
                v = await access(False, p.base + e["o"], 0, e["n"])
            if waited:
                w = waits.setdefault(key, {"n": 0, "max": 0})
                w["n"] += 1
                w["max"] = max(w["max"], waited)
            diff = (v ^ e["v"]) & mask
            if diff == 0:
                rep.d["stats"]["reads_waited"] += 1
            elif diff & ~kb == 0:
                # the same bits as before: one row per difference, counted here
                rep.d["stats"]["reads_known_diff"] = rep.d["stats"].get("reads_known_diff", 0) + 1
                rep.d["repeats"][key] = rep.d["repeats"].get(key, 0) + 1
            else:
                known[key] = kb | diff
                rep.mismatch(n, "read", key, emu=f"0x{e['v']:x}", rtl=f"0x{v:x}",
                             note=f"bits 0x{diff:x} differ after {waited} cycles"
                             + (f"; after the system reset at event {sysreset_at}: did the RTL reset?"
                                if sysreset_at is not None else ""))
            continue
        if t == "i":
            lines = irqs.get(e["p"])
            if not lines or e["l"] >= len(lines):
                continue
            s = lines[e["l"]]
            # Edge() on the whole vector: RisingEdge on a vector bit is not a thing
            t0 = cocotb.utils.get_sim_time("ps")
            limit_ps = budget * period_ps
            while s.v != e["v"]:
                left = limit_ps - (cocotb.utils.get_sim_time("ps") - t0)
                if left <= 0:
                    break
                await First(Edge(s.h), Timer(left, "ps"))
            ok = s.v == e["v"]
            rep.count("irq", ok)
            if not ok:
                rep.mismatch(n, "interrupt", f"{e['p']} line {e['l']}", emu=str(e["v"]), rtl=str(s.v),
                             note=f"RTL line did not follow within {budget} cycles")
            elif e["v"]:
                raise_times[f"{e['p']}.{e['l']}"].append((e["ns"], cocotb.utils.get_sim_time("ns")))
            continue
        if t == "o":
            g = gpios.get(e["p"])
            if not g:
                continue
            oe = g["oe"].v if g["oe"] else 0xFFFFFFFF
            waited = 0
            while ((g["o"].v ^ e["v"]) & oe) and waited < 1000:
                await ClockCycles(clk.h, 2)
                waited += 2
                oe = g["oe"].v if g["oe"] else 0xFFFFFFFF
            ok = not ((g["o"].v ^ e["v"]) & oe)
            rep.count("gpio", ok)
            if not ok:
                rep.mismatch(n, "gpio out", e["p"], emu=f"0x{e['v']:x}", rtl=f"0x{g['o'].v:x}",
                             note=f"compared on the pins the RTL drives (oe 0x{oe:x})")

    # let the last UART bytes and bus transactions finish
    for pname, u in uarts.items():
        want = tx_expect.get(pname, b"")
        waited = 0
        while len(u.got) < len(want) and waited < budget * 4:
            await ClockCycles(clk.h, 4096)
            waited += 4096
        ok = bytes(u.got[:len(want)]) == bytes(want) and len(u.got) == len(want)
        rep.count("uart_tx", ok)
        if not ok:
            i = next((k for k in range(min(len(want), len(u.got))) if want[k] != u.got[k]),
                     min(len(want), len(u.got)))
            rep.mismatch(len(events), "uart tx", pname,
                         emu=repr(bytes(want[max(0, i - 8):i + 16])),
                         rtl=repr(bytes(u.got[max(0, i - 8):i + 16])),
                         note=f"TX streams differ at byte {i} (emulator {len(want)} bytes, RTL {len(u.got)})")
    await ClockCycles(clk.h, 2000)
    for bname, q in bus_events.items():
        left = [ev["op"] for ev in q if ev["op"] not in ("cs",)]
        if left and bname not in uarts:
            rep.mismatch(len(events), "bus", bname, emu=f"{len(left)} more transaction(s): {left[:6]}",
                         rtl="not seen on the pins", note="the RTL did not perform them")

    for k, lst in raise_times.items():
        if len(lst) >= 3:
            de = [(b[0] - a[0]) / 1000 for a, b in zip(lst, lst[1:])]
            dr = [(b[1] - a[1]) / 1000 for a, b in zip(lst, lst[1:])]
            rep.d["timing"][k] = {"n": len(lst), "emu_us": round(sorted(de)[len(de) // 2], 2),
                                  "rtl_us": round(sorted(dr)[len(dr) // 2], 2)}
    rep.d["simulator"] = cocotb.SIM_NAME
    with open(conf["report"], "w") as f:
        json.dump(rep.d, f, indent=1)

