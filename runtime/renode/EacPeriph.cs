//
// eac runtime for Renode: the same table-driven peripheral as
// runtime/qemu/eac-periph.c, compiled by Renode at load time
// (`include @EacPeriph.cs`). It reads one peripheral from the
// chip.emu.json that `eac gen` writes and talks to the same Python
// board devices over the same JSON-lines bridge, so one chip description
// and one set of board devices drive both emulators.
//
//   UART0: Eac.Periph @ sysbus 0x40001000
//       spec: "/abs/path/chip.emu.json"
//       name: "UART0"
//   UART0: [0] -> nvic@0          (one line per interrupt output)
//
// Bridge ports come from the environment (EAC_BRIDGE_PORT,
// EAC_ASYNC_PORT); without them the board devices are absent, exactly
// like QEMU without the eac chardev. EAC_TRACE=1 logs every access.
//
// SPDX-License-Identifier: MIT
//
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using Antmicro.Renode.Core;
using Antmicro.Renode.Logging;
using Antmicro.Renode.Peripherals.Bus;
using Antmicro.Renode.Peripherals.Timers;
using Antmicro.Renode.Peripherals.UART;
using Antmicro.Renode.Time;

namespace Antmicro.Renode.Peripherals.Eac
{
    // One bridge connection per Renode process, shared by all peripherals.
    public static class Bridge
    {
        static readonly object Lock = new object();
        static TcpClient client;
        static StreamReader reader;
        static NetworkStream stream;
        static bool tried;
        static readonly Dictionary<string, Periph> hosts = new Dictionary<string, Periph>();
        static Thread asyncThread;

        public static bool Present { get { lock(Lock) { Connect(); return client != null; } } }

        static void Connect()
        {
            if(tried)
            {
                return;
            }
            tried = true;
            var p = Environment.GetEnvironmentVariable("EAC_BRIDGE_PORT");
            if(string.IsNullOrEmpty(p))
            {
                return;
            }
            try
            {
                client = new TcpClient("127.0.0.1", int.Parse(p));
                client.NoDelay = true;
                stream = client.GetStream();
                reader = new StreamReader(stream, Encoding.UTF8);
            }
            catch(Exception e)
            {
                Console.Error.WriteLine($"[eac] bridge connect failed: {e.Message}");
                client = null;
            }
        }

        public static JsonElement? Call(string bus, string body)
        {
            lock(Lock)
            {
                Connect();
                if(client == null)
                {
                    return null;
                }
                try
                {
                    var line = "{\"bus\":\"" + bus + "\"," + body + "}\n";
                    var b = Encoding.UTF8.GetBytes(line);
                    stream.Write(b, 0, b.Length);
                    var resp = reader.ReadLine();
                    if(resp == null)
                    {
                        client = null;
                        return null;
                    }
                    return JsonDocument.Parse(resp).RootElement.Clone();
                }
                catch(Exception e)
                {
                    Console.Error.WriteLine($"[eac] bridge error: {e.Message}; detaching");
                    client = null;
                    return null;
                }
            }
        }

        public static void RegisterHost(Periph p)
        {
            lock(hosts)
            {
                hosts[p.PeriphName] = p;
                if(asyncThread != null)
                {
                    return;
                }
                var port = Environment.GetEnvironmentVariable("EAC_ASYNC_PORT");
                if(string.IsNullOrEmpty(port))
                {
                    return;
                }
                asyncThread = new Thread(() => AsyncLoop(int.Parse(port))) { IsBackground = true, Name = "eac-async" };
                asyncThread.Start();
            }
        }

        static void AsyncLoop(int port)
        {
            try
            {
                using(var c = new TcpClient("127.0.0.1", port))
                using(var r = new StreamReader(c.GetStream(), Encoding.UTF8))
                {
                    string line;
                    while((line = r.ReadLine()) != null)
                    {
                        var bus = JsonDocument.Parse(line).RootElement.GetProperty("bus").GetString();
                        Periph p;
                        lock(hosts)
                        {
                            hosts.TryGetValue(bus, out p);
                        }
                        p?.HostPoll();
                    }
                }
            }
            catch(Exception e)
            {
                Console.Error.WriteLine($"[eac] async channel closed: {e.Message}");
            }
        }
    }

    public class Periph : IDoubleWordPeripheral, IWordPeripheral, IBytePeripheral, IKnownSize,
                          INumberedGPIOOutput, IUART
    {
        public Periph(IMachine machine, string spec, string name)
        {
            this.machine = machine;
            PeriphName = name;
            trace = Environment.GetEnvironmentVariable("EAC_TRACE") is string t && t != "" && t != "0";
            Load(spec, name);
            var lines = new Dictionary<int, IGPIO>();
            for(var i = 0; i < Math.Max(nirqs, 1); i++)
            {
                lines[i] = new GPIO();
            }
            Connections = lines;
            lineLevel = new bool[lines.Count];
            if(model == "timer")
            {
                timer = new LimitTimer(machine.ClockSource, clockHz, this, "timer", 0xFFFFFFFF,
                                       Direction.Descending, false, WorkMode.Periodic, true);
                timer.LimitReached += TimerTick;
            }
            if(model == "host")
            {
                Bridge.RegisterHost(this);
            }
            lock(All)
            {
                All[name] = this;
            }
            Reset();
        }

        // every eac peripheral by name (clock gates read other blocks)
        static readonly Dictionary<string, Periph> All = new Dictionary<string, Periph>();

        public string PeriphName { get; }
        public long Size => size;
        public IReadOnlyDictionary<int, IGPIO> Connections { get; }

        // ---- IUART (model: uart) --------------------------------------------
        public event Action<byte> CharReceived;
        public uint BaudRate => 115200;
        public Bits StopBits => Bits.One;
        public Parity ParityBit => Parity.None;

        public void WriteChar(byte value)
        {
            lock(locker)
            {
                // Renode's socket terminal does not wait for the UART (QEMU's chardev
                // does, through can_receive), so bytes the PC sends back-to-back are
                // queued here instead of overrunning a 16-byte FIFO: the queue
                // stands in for the line's baud-rate pacing.
                if(rxFifo.Count < 65536)
                {
                    rxFifo.Enqueue(value);
                }
                UpdateIrq();
            }
        }

        // ---- spec -------------------------------------------------------------
        class Reg
        {
            public string Name;
            public uint Offset, ResetValue, WMask, W1C, W0C, Trigger, Flags;
            public int BankReg1;        // banked: visible while (values[BankReg1-1] & BankMask) != 0 == BankWant
            public uint BankMask;
            public bool BankWant;
        }

        struct Bind
        {
            public int Reg1;
            public uint Mask;
            public bool Inv;     // one-bit role bound inverted ("!REG.FIELD")
            public bool Bound => Reg1 > 0 && Mask != 0;
        }

        static readonly Dictionary<string, JsonElement> SpecCache = new Dictionary<string, JsonElement>();

        static readonly string[] RoleNames = {
            "tx_data", "rx_data", "tx_ready", "rx_valid", "rx_irq_en", "tx_irq_en",
            "load", "count", "enable", "irq_en", "irq_flag", "periodic",
            "out", "in", "dir", "set", "clr",
            "addr", "start", "stop", "write", "read", "read_dir",
            "nack", "done", "busy", "cs",
            "arg", "cmd_index", "cmd_trigger", "resp0", "resp1",
            "resp2", "resp3", "data", "error", "data_ready",
            "xfer_done", "cmd_done",
            "prescale",
            "bus_busy",
            "send_nack",
        };

        void Load(string specPath, string name)
        {
            JsonElement root;
            lock(SpecCache)
            {
                if(!SpecCache.TryGetValue(specPath, out root))
                {
                    root = JsonDocument.Parse(File.ReadAllText(specPath)).RootElement.Clone();
                    SpecCache[specPath] = root;
                }
            }
            JsonElement p = default;
            var found = false;
            foreach(var e in root.GetProperty("peripherals").EnumerateArray())
            {
                if(e.GetProperty("name").GetString() == name)
                {
                    p = e;
                    found = true;
                    break;
                }
            }
            if(!found)
            {
                throw new ArgumentException($"eac: peripheral {name} not in {specPath}");
            }
            model = p.GetProperty("model").GetString();
            size = p.TryGetProperty("size", out var sz) ? sz.GetInt64() : 0x1000;
            clockHz = p.TryGetProperty("clock_hz", out var ch) ? ch.GetInt64() : 1000000;
            countUp = p.TryGetProperty("count_up", out var cu) && cu.GetBoolean();
            periodicDefault = !p.TryGetProperty("periodic_default", out var pd) || pd.GetBoolean();
            nirqs = p.TryGetProperty("irqs", out var il) ? il.GetArrayLength() : 1;
            regs = new List<Reg>();
            if(p.TryGetProperty("regs", out var rl))
            {
                foreach(var r in rl.EnumerateArray())
                {
                    var reg = new Reg {
                        Name = r.GetProperty("name").GetString(),
                        Offset = U(r, "offset", 0), ResetValue = U(r, "reset", 0),
                        WMask = U(r, "wmask", 0xFFFFFFFF), W1C = U(r, "w1c", 0),
                        W0C = U(r, "w0c", 0), Trigger = U(r, "trigger", 0), Flags = U(r, "flags", 0)
                    };
                    if(r.TryGetProperty("bank", out var bk))
                    {
                        reg.BankReg1 = bk[0].GetInt32();
                        reg.BankMask = (uint)bk[1].GetUInt64();
                        reg.BankWant = bk[2].GetInt32() != 0;
                    }
                    regs.Add(reg);
                }
            }
            values = new uint[Math.Max(regs.Count, 1)];
            bind = new Bind[RoleNames.Length];
            if(p.TryGetProperty("bind", out var b))
            {
                for(var i = 0; i < RoleNames.Length; i++)
                {
                    if(b.TryGetProperty(RoleNames[i], out var v))
                    {
                        bind[i] = new Bind { Reg1 = v[0].GetInt32(), Mask = (uint)v[1].GetUInt64(), Inv = v.GetArrayLength() == 3 };
                    }
                }
            }
            mirrors = new List<Tuple<Bind, Bind, Bind>>();
            if(p.TryGetProperty("mirrors", out var ml))
            {
                foreach(var e in ml.EnumerateArray())
                {
                    var andEn = e.GetArrayLength() >= 6
                        ? new Bind { Reg1 = e[4].GetInt32(), Mask = (uint)e[5].GetUInt64() } : new Bind();
                    mirrors.Add(Tuple.Create(new Bind { Reg1 = e[0].GetInt32(), Mask = (uint)e[1].GetUInt64() },
                                             new Bind { Reg1 = e[2].GetInt32(), Mask = (uint)e[3].GetUInt64() }, andEn));
                }
            }
            irqSources = Pairs(p, "irq_sources");
            clears = new List<Tuple<Bind, Bind, bool>>();
            if(p.TryGetProperty("clears", out var cl))
            {
                foreach(var e in cl.EnumerateArray())
                {
                    clears.Add(Tuple.Create(new Bind { Reg1 = e[0].GetInt32(), Mask = (uint)e[1].GetUInt64() },
                                            new Bind { Reg1 = e[2].GetInt32(), Mask = (uint)e[3].GetUInt64() },
                                            e[4].GetInt32() != 0));
                }
            }
            if(p.TryGetProperty("gate", out var g))
            {
                gatePeriph = g.GetProperty("p").GetString();
                gate = new Bind { Reg1 = g.GetProperty("reg1").GetInt32(), Mask = (uint)g.GetProperty("mask").GetUInt64() };
            }
            oneshotClearsEnable = p.TryGetProperty("oneshot_clears_enable", out var oc) && oc.GetBoolean();
            addressInTx = p.TryGetProperty("address_in_tx", out var at) && at.GetBoolean();
            stopClearsNack = p.TryGetProperty("stop_clears_nack", out var scn) && scn.GetBoolean();
            readSetsNack = p.TryGetProperty("read_sets_nack", out var rsn) && rsn.GetBoolean();
            regShift = p.TryGetProperty("reg_shift", out var rs) ? rs.GetInt32() : 0;
            if(p.TryGetProperty("sysreset", out var sr))
            {
                sysreset = new Bind { Reg1 = sr[0].GetInt32(), Mask = (uint)sr[1].GetUInt64() };
                sysresetKeyed = sr.GetArrayLength() >= 3;
                if(sysresetKeyed) sysresetKey = (uint)sr[2].GetUInt64();
            }
            if(p.TryGetProperty("reset_cause", out var rc))
            {
                resetCause = new Bind { Reg1 = rc[0].GetInt32(), Mask = (uint)rc[1].GetUInt64() };
            }
        }

        static uint U(JsonElement e, string k, uint def)
        {
            return e.TryGetProperty(k, out var v) ? (uint)v.GetUInt64() : def;
        }

        static List<Tuple<Bind, Bind>> Pairs(JsonElement p, string key)
        {
            var l = new List<Tuple<Bind, Bind>>();
            if(p.TryGetProperty(key, out var a))
            {
                foreach(var e in a.EnumerateArray())
                {
                    l.Add(Tuple.Create(new Bind { Reg1 = e[0].GetInt32(), Mask = (uint)e[1].GetUInt64() },
                                       new Bind { Reg1 = e[2].GetInt32(), Mask = (uint)e[3].GetUInt64() }));
                }
            }
            return l;
        }

        // ---- field helpers (same semantics as the C runtime) -------------------
        int R(string role) => Array.IndexOf(RoleNames, role);
        bool Bound(string role) => bind[R(role)].Bound;
        bool RoleIn(string role, int idx) => Bound(role) && bind[R(role)].Reg1 - 1 == idx;
        static int Ctz(uint m) { var n = 0; while(((m >> n) & 1) == 0 && n < 32) n++; return n; }

        uint BGet(Bind b)
        {
            if(!b.Bound)
            {
                return 0;
            }
            var v = (values[b.Reg1 - 1] & b.Mask) >> Ctz(b.Mask);
            return b.Inv ? (v == 0 ? 1u : 0u) : v;
        }
        void BSet(Bind b, uint v)
        {
            if(b.Bound)
            {
                if(b.Inv)
                {
                    v = (v & 1) == 0 ? 1u : 0u;
                }
                values[b.Reg1 - 1] = (values[b.Reg1 - 1] & ~b.Mask) | ((v << Ctz(b.Mask)) & b.Mask);
            }
        }
        uint Get(string role) => BGet(bind[R(role)]);
        void Set(string role, uint v) => BSet(bind[R(role)], v);
        uint WVal(string role, int idx, uint val)
        {
            if(!RoleIn(role, idx))
            {
                return Get(role);
            }
            var m = bind[R(role)].Mask;
            if(bind[R(role)].Inv)
            {
                return (val & m) == 0 ? 1u : 0u;
            }
            return (val & m) >> Ctz(m);
        }
        bool Hit(string role, int idx, uint val, uint bm) => RoleIn(role, idx) && (val & bm & bind[R(role)].Mask) != 0;

        void Refresh()
        {
            if(Bound("tx_ready")) Set("tx_ready", 0xFFFFFFFF);
            if(Bound("busy")) Set("busy", 0);
            if(model == "uart" && Bound("rx_valid")) Set("rx_valid", rxFifo.Count > 0 ? 1u : 0u);
            foreach(var m in mirrors)
            {
                var v = BGet(m.Item2);
                if(m.Item3.Bound && BGet(m.Item3) == 0) v = 0;
                BSet(m.Item1, v);
            }
        }

        void UpdateIrq()
        {
            if(model == "host")
            {
                return;
            }
            if(model == "ns16550")
            {
                SetLine(0, (NsIir() & 1) == 0);
                return;
            }
            Refresh();
            var en = Bound("irq_en") && Get("irq_en") != 0;
            var lvl = false;
            switch(model)
            {
            case "uart":
                lvl = (Get("rx_irq_en") != 0 && rxFifo.Count > 0) || Get("tx_irq_en") != 0;
                break;
            case "timer":
                if(!Bound("irq_en")) en = true;
                lvl = Get("irq_flag") != 0 && en;
                break;
            case "i2c":
            case "spi":
                lvl = Get("done") != 0 && en;
                break;
            case "mmc":
                lvl = (Get("cmd_done") != 0 || Get("xfer_done") != 0) && en;
                break;
            }
            foreach(var s in irqSources)
            {
                lvl |= BGet(s.Item1) != 0 && BGet(s.Item2) != 0;
            }
            SetLine(0, lvl);
        }

        // ---- timer ----------------------------------------------------------------
        bool TimerPeriodic => Bound("periodic") ? Get("periodic") != 0 : periodicDefault;

        void TimerTick()
        {
            lock(locker)
            {
                if(trace) Console.Error.WriteLine($"[eac] {PeriphName} timer period elapsed");
                if(Bound("irq_flag"))
                {
                    values[bind[R("irq_flag")].Reg1 - 1] |= bind[R("irq_flag")].Mask;
                }
                if(!TimerPeriodic)
                {
                    timer.Enabled = false;
                    running = false;
                    expired = true;
                    if(oneshotClearsEnable) Set("enable", 0);
                }
                UpdateIrq();
            }
        }

        void TimerSync(bool loadWritten)
        {
            var en = !Bound("enable") || Get("enable") != 0;
            var load = Get("load");
            var hz = clockHz;
            if(Bound("prescale"))
            {
                hz = clockHz / ((long)Get("prescale") + 1);
            }
            if(hz > 0 && timer.Frequency != hz)
            {
                timer.Frequency = hz;
            }
            // QEMU's ptimer (WRAP_AFTER_ONE_PERIOD) gives LOAD+1 ticks per period; match it
            if(loadWritten || (en && !running && load != 0))
            {
                timer.Limit = (ulong)load + 1;
                timer.Mode = TimerPeriodic ? WorkMode.Periodic : WorkMode.OneShot;
            }
            if(!en)
            {
                expired = false;    // enable 1 -> 0 -> 1 re-arms a one-shot
            }
            if(en && !running && !expired && load != 0)
            {
                timer.Value = timer.Limit;
                timer.Enabled = true;
                running = true;
            }
            else if(!en && running)
            {
                timer.Enabled = false;
                running = false;
            }
        }

        uint TimerCount()
        {
            var c = running ? (uint)Math.Max((long)timer.Value - 1, 0) : 0;
            return countUp ? Get("load") - c : c;
        }

        // ---- buses -----------------------------------------------------------------
        static bool Ack(JsonElement? r) => r.HasValue && r.Value.TryGetProperty("ack", out var a) && a.GetBoolean();
        static long Num(JsonElement? r, string k, long def) => r.HasValue && r.Value.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetInt64() : def;

        void I2CWrite(int idx, uint val, uint bm)
        {
            var any = false;
            var addrPhase = false;
            if(Bound("enable") && Get("enable") == 0)
            {
                return;     // core disabled: commands are ignored
            }
            if(Hit("start", idx, val, bm))
            {
                var addr = WVal("addr", idx, val);
                var rd = WVal("read_dir", idx, val) != 0;
                if(addressInTx)
                {
                    // START + WRITE: the TX byte is the address byte (OpenCores I2C)
                    var b0 = WVal("tx_data", idx, val) & 0xFF;
                    addr = b0 >> 1;
                    rd = (b0 & 1) != 0;
                    addrPhase = true;
                }
                var r = Bridge.Call(PeriphName, $"\"op\":\"start\",\"addr\":{addr},\"read\":{(rd ? "true" : "false")}");
                Set("nack", Ack(r) ? 0u : 1u);
                Set("bus_busy", 1);
                any = true;
            }
            if(Hit("write", idx, val, bm) && !addrPhase)
            {
                var r = Bridge.Call(PeriphName, $"\"op\":\"write\",\"data\":{WVal("tx_data", idx, val) & 0xFF}");
                Set("nack", Ack(r) ? 0u : 1u);
                any = true;
            }
            if(Hit("read", idx, val, bm))
            {
                var r = Bridge.Call(PeriphName, "\"op\":\"read\"");
                Set("rx_data", (uint)Num(r, "data", 0xFF));
                if(readSetsNack) Set("nack", WVal("send_nack", idx, val) & 1);
                any = true;
            }
            if(Hit("stop", idx, val, bm))
            {
                Bridge.Call(PeriphName, "\"op\":\"stop\"");
                Set("bus_busy", 0);
                if(stopClearsNack) Set("nack", 0);
                any = true;
            }
            if(any) Set("done", 1);
        }

        void SpiWrite(int idx, uint old, uint val, uint bm)
        {
            if(RoleIn("cs", idx) && ((old ^ values[idx]) & bind[R("cs")].Mask) != 0)
            {
                Bridge.Call(PeriphName, $"\"op\":\"cs\",\"value\":{Get("cs")}");
            }
            if(RoleIn("tx_data", idx) && (bm & bind[R("tx_data")].Mask) != 0)
            {
                var r = Bridge.Call(PeriphName, $"\"op\":\"xfer\",\"data\":{WVal("tx_data", idx, val)}");
                Set("rx_data", (uint)Num(r, "data", 0xFF));
                Set("rx_valid", 1);
                Set("done", 1);
            }
        }

        void MmcWrite(int idx, uint val, uint bm)
        {
            var fire = Bound("cmd_trigger") ? Hit("cmd_trigger", idx, val, bm) : RoleIn("cmd_index", idx);
            if(fire)
            {
                var r = Bridge.Call(PeriphName, $"\"op\":\"cmd\",\"index\":{WVal("cmd_index", idx, val)},\"arg\":{Get("arg")}");
                mmcRx.Clear();
                mmcRxPos = 0;
                mmcTx.Clear();
                mmcTxExpect = 0;
                foreach(var role in new[] { "resp0", "resp1", "resp2", "resp3" }) Set(role, 0);
                Set("xfer_done", 0);
                if(!r.HasValue || (r.Value.TryGetProperty("error", out var er) && er.GetBoolean()))
                {
                    Set("error", 1);
                }
                else
                {
                    if(r.Value.TryGetProperty("resp", out var rl))
                    {
                        var i = 0;
                        foreach(var v in rl.EnumerateArray())
                        {
                            if(i < 4) Set("resp" + i, (uint)v.GetUInt64());
                            i++;
                        }
                    }
                    if(r.Value.TryGetProperty("data", out var d) && d.GetString() is string hex)
                    {
                        for(var i = 0; i + 1 < hex.Length; i += 2) mmcRx.Add(Convert.ToByte(hex.Substring(i, 2), 16));
                    }
                    mmcTxExpect = (int)Num(r, "write_len", 0);
                }
                Set("cmd_done", 1);
            }
            if(RoleIn("data", idx) && mmcTxExpect > 0 && !fire)
            {
                mmcTx.AddRange(BitConverter.GetBytes(val));
                if(mmcTx.Count >= mmcTxExpect)
                {
                    var hex = string.Concat(mmcTx.Take(mmcTxExpect).Select(x => x.ToString("x2")));
                    var r = Bridge.Call(PeriphName, $"\"op\":\"write_data\",\"data\":\"{hex}\"");
                    if(!r.HasValue || (r.Value.TryGetProperty("error", out var er) && er.GetBoolean())) Set("error", 1);
                    mmcTxExpect = 0;
                    mmcTx.Clear();
                    Set("xfer_done", 1);
                }
            }
        }

        void GpioPublish(uint nv)
        {
            if(nv == gpioOut) return;
            if(trace) Console.Error.WriteLine($"[eac] {PeriphName} OUT 0x{gpioOut:x8} -> 0x{nv:x8}");
            gpioOut = nv;
            Rec($"\"t\":\"o\",\"p\":\"{PeriphName}\",\"v\":{nv}");
            Bridge.Call(PeriphName, $"\"op\":\"out\",\"value\":{nv}");
        }

        // ---- host model ----------------------------------------------------------
        void HostApply(JsonElement? r)
        {
            if(!r.HasValue || !r.Value.TryGetProperty("irq", out var v)) return;
            var lv = (uint)v.GetInt64();
            for(var i = 0; i < Math.Max(nirqs, 1); i++)
            {
                if((((lv ^ hostIrq) >> i) & 1) != 0) SetLine(i, ((lv >> i) & 1) != 0);
            }
            hostIrq = lv;
        }

        public void HostPoll()
        {
            machine.ScheduleAction(TimeInterval.Empty, _ =>
            {
                lock(locker) HostApply(Bridge.Call(PeriphName, "\"op\":\"irq\""));
            });
        }

        // ---- MMIO ----------------------------------------------------------------
        bool InBank(Reg r) => r.BankReg1 <= 0 || ((values[r.BankReg1 - 1] & r.BankMask) != 0) == r.BankWant;

        // registers may share an offset (read-only/write-only pair, exclusive banks)
        int Find(long off, bool write)
        {
            var any = -1;
            for(var i = 0; i < regs.Count; i++)
            {
                var r = regs[i];
                if(r.Offset != off || !InBank(r)) continue;
                if(write ? (r.Flags & 1) == 0 : (r.Flags & 2) == 0) return i;
                if(any < 0) any = i;
            }
            return any;
        }

        // clock gate: false while the gating bit in another block is 0
        bool ClockOn()
        {
            if(gatePeriph == null) return true;
            Periph g;
            lock(All)
            {
                if(!All.TryGetValue(gatePeriph, out g)) return true;
            }
            bool on;
            lock(g.locker)
            {
                g.Refresh();
                on = g.BGet(gate) != 0;
            }
            if(!on && !gateWarned)
            {
                gateWarned = true;
                this.Log(LogLevel.Warning, "{0} accessed while its clock is off ({1} gate bit is 0): reads return 0, writes are dropped", PeriphName, gatePeriph);
            }
            return on;
        }

        // ---- ns16550 ---------------------------------------------------------------
        int NsTrigger() => (nsFcr & 1) != 0 ? new[] { 1, 4, 8, 14 }[nsFcr >> 6] : 1;

        uint NsIir()
        {
            uint fifo = (nsFcr & 1) != 0 ? 0xC0u : 0u;
            if((nsIer & 1) != 0 && rxFifo.Count >= NsTrigger()) return fifo | 0x04;
            if((nsIer & 1) != 0 && rxFifo.Count > 0) return fifo | 0x0C;
            if((nsIer & 2) != 0 && nsThrePend) return fifo | 0x02;
            return fifo | 0x01;
        }

        string NsName(int n, bool write)
        {
            if((nsLcr & 0x80) != 0 && n < 2) return n == 1 ? "DLM" : "DLL";
            return (write ? new[] { "THR", "IER", "FCR", "LCR", "MCR", "LSR", "MSR", "SCR" }
                          : new[] { "RBR", "IER", "IIR", "LCR", "MCR", "LSR", "MSR", "SCR" })[n & 7];
        }

        uint NsRead(long off)
        {
            if((off & ((1 << regShift) - 1)) != 0) return 0;
            var n = (int)(off >> regShift);
            var dlab = (nsLcr & 0x80) != 0;
            uint v = 0;
            switch(n)
            {
            case 0:
                if(dlab) v = nsDll;
                else if(rxFifo.Count > 0) v = rxFifo.Dequeue();
                break;
            case 1: v = dlab ? nsDlm : nsIer; break;
            case 2:
                v = NsIir();
                if((v & 0x0F) == 0x02) nsThrePend = false;     // reading IIR clears THRE
                break;
            case 3: v = nsLcr; break;
            case 4: v = nsMcr; break;
            case 5: v = (rxFifo.Count > 0 ? 1u : 0u) | 0x60; break;
            case 7: v = nsScr; break;
            }
            if(trace) Console.Error.WriteLine($"[eac] {PeriphName} R {NsName(n, false),-10} = 0x{v:x8}");
            UpdateIrq();
            return v;
        }

        void NsWrite(long off, uint v)
        {
            if((off & ((1 << regShift) - 1)) != 0) return;
            var n = (int)(off >> regShift);
            var dlab = (nsLcr & 0x80) != 0;
            var c = (byte)v;
            if(trace) Console.Error.WriteLine($"[eac] {PeriphName} W {NsName(n, true),-10} <- 0x{v:x8}");
            switch(n)
            {
            case 0:
                if(dlab) nsDll = c;
                else
                {
                    CharReceived?.Invoke(c);
                    nsThrePend = true;          // sent at once: THR empty again
                }
                break;
            case 1:
                if(dlab) nsDlm = c;
                else
                {
                    if((c & 2) != 0 && (nsIer & 2) == 0) nsThrePend = true;
                    nsIer = (byte)(c & 0x0F);
                }
                break;
            case 2:
                nsFcr = (byte)(c & 0xC1);
                if((c & 2) != 0) rxFifo.Clear();
                break;
            case 3: nsLcr = c; break;
            case 4: nsMcr = (byte)(c & 0x1F); break;
            case 7: nsScr = c; break;
            }
            UpdateIrq();
        }

        // ---- `eac test --record`: same JSON lines as the QEMU runtime (input of eac cosim)
        static readonly object recLock = new object();
        static System.IO.StreamWriter recFile;
        static bool recChecked;

        void Rec(string body)
        {
            lock(recLock)
            {
                if(!recChecked)
                {
                    recChecked = true;
                    var p = Environment.GetEnvironmentVariable("EAC_TRACE_FILE");
                    if(!string.IsNullOrEmpty(p))
                    {
                        var fs = new System.IO.FileStream(p, System.IO.FileMode.Append, System.IO.FileAccess.Write,
                                                          System.IO.FileShare.ReadWrite | System.IO.FileShare.Delete);
                        recFile = new System.IO.StreamWriter(fs) { AutoFlush = true };
                    }
                }
                if(recFile == null) return;
                var ns = (long)(machine.ElapsedVirtualTime.TimeElapsed.TotalSeconds * 1e9);
                // the bridge (Python) appends device transactions to the same file while this
                // runtime waits for it; .NET has no O_APPEND, so go to the real end every time
                recFile.BaseStream.Seek(0, System.IO.SeekOrigin.End);
                recFile.Write("{\"ns\":" + ns + "," + body + "}\n");
            }
        }

        void SetLine(int i, bool level)
        {
            if(lineLevel[i] != level)
            {
                lineLevel[i] = level;
                Rec($"\"t\":\"i\",\"p\":\"{PeriphName}\",\"l\":{i},\"v\":{(level ? 1 : 0)}");
            }
            Connections[i].Set(level);
        }

        uint Read(long off, int size)
        {
            var on = ClockOn();
            var v = ReadInner(off, size);
            Rec($"\"t\":\"r\",\"p\":\"{PeriphName}\",\"o\":{off},\"n\":{size},\"v\":{v}" + (on ? "" : ",\"g\":1"));
            return v;
        }

        void Write(long off, uint val0, int size)
        {
            var on = ClockOn();
            Rec($"\"t\":\"w\",\"p\":\"{PeriphName}\",\"o\":{off},\"n\":{size},\"v\":{val0}" + (on ? "" : ",\"g\":1"));
            WriteInner(off, val0, size);
        }

        uint ReadInner(long off, int size)
        {
            if(!ClockOn())
            {
                if(trace) Console.Error.WriteLine($"[eac] {PeriphName} R +0x{off:x3} = 0 (clock off)");
                return 0;
            }
            lock(locker)
            {
                if(model == "ns16550") return NsRead(off);
                if(model == "host")
                {
                    var r = Bridge.Call(PeriphName, $"\"op\":\"rd\",\"off\":{off},\"size\":{size}");
                    HostApply(r);
                    var hv = (uint)Num(r, "value", 0);
                    if(trace) Console.Error.WriteLine($"[eac] {PeriphName} R +0x{off:x3} = 0x{hv:x8} (host)");
                    return hv;
                }
                var idx = Find(off & ~3L, false);
                if(idx < 0)
                {
                    this.Log(LogLevel.Warning, "read of unmodelled offset 0x{0:X}", off);
                    if(trace) Console.Error.WriteLine($"[eac] {PeriphName} R +0x{off:x3} ?? (unmodelled)");
                    return 0;
                }
                Refresh();
                if(model == "timer" && RoleIn("count", idx)) Set("count", TimerCount());
                if(model == "gpio" && RoleIn("in", idx) && Bridge.Present)
                {
                    Set("in", (uint)Num(Bridge.Call(PeriphName, "\"op\":\"read_in\""), "value", 0));
                }
                if(model == "mmc" && RoleIn("data_ready", idx)) Set("data_ready", mmcRxPos < mmcRx.Count ? 1u : 0u);
                var v = values[idx];
                if(model == "uart" && RoleIn("rx_data", idx))
                {
                    var m = bind[R("rx_data")].Mask;
                    byte c = rxFifo.Count > 0 ? rxFifo.Dequeue() : (byte)0;
                    v = (v & ~m) | (((uint)c << Ctz(m)) & m);
                    UpdateIrq();
                }
                if(model == "spi" && RoleIn("rx_data", idx)) Set("rx_valid", 0);
                if(model == "mmc" && RoleIn("data", idx))
                {
                    uint w = 0;
                    for(var i = 0; i < 4 && mmcRxPos < mmcRx.Count; i++) w |= (uint)mmcRx[mmcRxPos++] << (8 * i);
                    v = w;
                    if(mmcRx.Count > 0 && mmcRxPos >= mmcRx.Count)
                    {
                        Set("xfer_done", 1);
                        UpdateIrq();
                    }
                }
                if((regs[idx].Flags & 2) != 0) v = 0;
                if(trace) Console.Error.WriteLine($"[eac] {PeriphName} R {regs[idx].Name,-10} = 0x{v:x8}");
                v >>= (int)(off & 3) * 8;
                return size == 4 ? v : v & ((1u << (size * 8)) - 1);
            }
        }

        void WriteInner(long off, uint val0, int size)
        {
            if(!ClockOn())
            {
                if(trace) Console.Error.WriteLine($"[eac] {PeriphName} W +0x{off:x3} <- 0x{val0:x8} dropped (clock off)");
                return;
            }
            lock(locker)
            {
                if(model == "ns16550")
                {
                    NsWrite(off, val0);
                    return;
                }
                if(model == "host")
                {
                    if(trace) Console.Error.WriteLine($"[eac] {PeriphName} W +0x{off:x3} <- 0x{val0:x8} (host)");
                    HostApply(Bridge.Call(PeriphName, $"\"op\":\"wr\",\"off\":{off},\"size\":{size},\"value\":{val0}"));
                    return;
                }
                var idx = Find(off & ~3L, true);
                var shift = (int)(off & 3) * 8;
                var bm = (size == 4 ? 0xFFFFFFFFu : ((1u << (size * 8)) - 1)) << shift;
                var val = val0 << shift;
                if(idx < 0)
                {
                    this.Log(LogLevel.Warning, "write of unmodelled offset 0x{0:X} <- 0x{1:X}", off, val0);
                    if(trace) Console.Error.WriteLine($"[eac] {PeriphName} W +0x{off:x3} ?? <- 0x{val0:x8} (unmodelled)");
                    return;
                }
                var r = regs[idx];
                if(trace) Console.Error.WriteLine($"[eac] {PeriphName} W {r.Name,-10} <- 0x{val:x8}");
                if((r.Flags & 1) != 0) return;
                var old = values[idx];
                var wm = r.WMask & bm;
                values[idx] = (old & ~wm) | (val & wm);
                values[idx] &= ~(val & r.W1C & bm);
                values[idx] &= ~(~val & r.W0C & bm);
                foreach(var c in clears)
                {
                    if(c.Item1.Reg1 - 1 == idx && (c.Item3 || (val & bm & c.Item1.Mask) != 0))
                    {
                        values[c.Item2.Reg1 - 1] &= ~c.Item2.Mask;
                    }
                }
                if(sysreset.Bound && sysreset.Reg1 - 1 == idx &&
                   (sysresetKeyed ? (bm == 0xFFFFFFFF && val == sysresetKey) : (val & bm & sysreset.Mask) != 0))
                {
                    if(trace) Console.Error.WriteLine($"[eac] {PeriphName} {regs[idx].Name}: system reset requested");
                    causePending = resetCause.Bound;
                    Rec($"\"t\":\"x\",\"p\":\"{PeriphName}\"");   // system reset (eac cosim)
                    machine.RequestReset();
                    // RequestReset acts at the next synchronisation point; the chip resets
                    // within clocks of the write. Halt the CPU so no instruction after the
                    // write runs; Reset() below lets it go again.
                    if(machine.SystemBus.TryGetCurrentCPU(out var rcpu))
                    {
                        rcpu.IsHalted = true;
                        haltedCpu = rcpu;
                    }
                }
                switch(model)
                {
                case "uart":
                    if(RoleIn("tx_data", idx) && (bm & bind[R("tx_data")].Mask) != 0)
                    {
                        CharReceived?.Invoke((byte)WVal("tx_data", idx, val));
                    }
                    break;
                case "timer":
                    if(RoleIn("load", idx))
                    {
                        expired = false;    // writing LOAD re-arms a one-shot
                    }
                    TimerSync(RoleIn("load", idx) || RoleIn("prescale", idx));
                    break;
                case "gpio":
                    var nv = Get("out");
                    if(RoleIn("clr", idx)) nv &= ~WVal("clr", idx, val);
                    if(RoleIn("set", idx)) nv |= WVal("set", idx, val);
                    Set("out", nv);
                    GpioPublish(Get("out"));
                    break;
                case "i2c":
                    I2CWrite(idx, val, bm);
                    break;
                case "spi":
                    SpiWrite(idx, old, val, bm);
                    break;
                case "mmc":
                    MmcWrite(idx, val, bm);
                    break;
                }
                values[idx] &= ~r.Trigger;
                UpdateIrq();
            }
        }

        public uint ReadDoubleWord(long offset) => Read(offset, 4);
        public void WriteDoubleWord(long offset, uint value) => Write(offset, value, 4);
        public ushort ReadWord(long offset) => (ushort)Read(offset, 2);
        public void WriteWord(long offset, ushort value) => Write(offset, value, 2);
        public byte ReadByte(long offset) => (byte)Read(offset, 1);
        public void WriteByte(long offset, byte value) => Write(offset, value, 1);

        public void Reset()
        {
            lock(locker)
            {
                for(var i = 0; i < regs.Count; i++)
                {
                    // KEEP (4): only power-on reset clears it; later resets are system resets
                    if(!(porDone && (regs[i].Flags & 4) != 0)) values[i] = regs[i].ResetValue;
                }
                if(causePending)
                {
                    values[resetCause.Reg1 - 1] |= resetCause.Mask;
                    causePending = false;
                }
                porDone = true;
                if(haltedCpu != null)
                {
                    haltedCpu.IsHalted = false;
                    haltedCpu = null;
                }
                rxFifo.Clear();
                if(timer != null)
                {
                    timer.Enabled = false;
                }
                running = false;
                expired = false;
                gpioOut = Get("out");
                mmcRx.Clear();
                mmcTx.Clear();
                mmcRxPos = 0;
                mmcTxExpect = 0;
                hostIrq = 0;
                nsIer = nsMcr = nsScr = nsDll = nsDlm = nsFcr = 0;
                nsLcr = 0x03;
                nsThrePend = false;
                foreach(var c in Connections.Values) c.Unset();
                for(var i = 0; i < lineLevel.Length; i++) lineLevel[i] = false;
            }
        }

        readonly IMachine machine;
        readonly object locker = new object();
        readonly bool trace;
        string model;
        long size, clockHz;
        bool countUp, periodicDefault, running, expired;
        int nirqs;
        List<Reg> regs;
        uint[] values;
        Bind[] bind;
        List<Tuple<Bind, Bind>> irqSources;
        List<Tuple<Bind, Bind, Bind>> mirrors;
        List<Tuple<Bind, Bind, bool>> clears;
        string gatePeriph;
        Bind gate;
        bool gateWarned, oneshotClearsEnable, addressInTx, stopClearsNack, readSetsNack;
        Bind sysreset, resetCause;
        bool[] lineLevel;
        bool sysresetKeyed, causePending, porDone;
        Antmicro.Renode.Peripherals.CPU.ICPU haltedCpu;
        uint sysresetKey;
        int regShift;
        byte nsIer, nsLcr, nsMcr, nsScr, nsDll, nsDlm, nsFcr;
        bool nsThrePend;
        readonly Queue<byte> rxFifo = new Queue<byte>();
        readonly LimitTimer timer;
        uint gpioOut, hostIrq;
        readonly List<byte> mmcRx = new List<byte>();
        readonly List<byte> mmcTx = new List<byte>();
        int mmcRxPos, mmcTxExpect;
    }
}
