//
// chipemu runtime for Renode: the same table-driven peripheral as
// runtime/qemu/chipemu-periph.c, compiled by Renode at load time
// (`include @ChipEmuPeriph.cs`). It reads one peripheral from the
// chip.emu.json that `chipemu gen` writes and talks to the same Python
// board devices over the same JSON-lines bridge, so one chip description
// and one set of board devices drive both emulators.
//
//   UART0: ChipEmu.Periph @ sysbus 0x40001000
//       spec: "/abs/path/chip.emu.json"
//       name: "UART0"
//   UART0: [0] -> nvic@0          (one line per interrupt output)
//
// Bridge ports come from the environment (CHIPEMU_BRIDGE_PORT,
// CHIPEMU_ASYNC_PORT); without them the board devices are absent, exactly
// like QEMU without the chipemu chardev. CHIPEMU_TRACE=1 logs every access.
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

namespace Antmicro.Renode.Peripherals.ChipEmu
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
            var p = Environment.GetEnvironmentVariable("CHIPEMU_BRIDGE_PORT");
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
                Console.Error.WriteLine($"[chipemu] bridge connect failed: {e.Message}");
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
                    Console.Error.WriteLine($"[chipemu] bridge error: {e.Message}; detaching");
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
                var port = Environment.GetEnvironmentVariable("CHIPEMU_ASYNC_PORT");
                if(string.IsNullOrEmpty(port))
                {
                    return;
                }
                asyncThread = new Thread(() => AsyncLoop(int.Parse(port))) { IsBackground = true, Name = "chipemu-async" };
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
                Console.Error.WriteLine($"[chipemu] async channel closed: {e.Message}");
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
            trace = Environment.GetEnvironmentVariable("CHIPEMU_TRACE") is string t && t != "" && t != "0";
            Load(spec, name);
            var lines = new Dictionary<int, IGPIO>();
            for(var i = 0; i < Math.Max(nirqs, 1); i++)
            {
                lines[i] = new GPIO();
            }
            Connections = lines;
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
            Reset();
        }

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
                throw new ArgumentException($"chipemu: peripheral {name} not in {specPath}");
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
                    regs.Add(new Reg {
                        Name = r.GetProperty("name").GetString(),
                        Offset = U(r, "offset", 0), ResetValue = U(r, "reset", 0),
                        WMask = U(r, "wmask", 0xFFFFFFFF), W1C = U(r, "w1c", 0),
                        W0C = U(r, "w0c", 0), Trigger = U(r, "trigger", 0), Flags = U(r, "flags", 0)
                    });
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
            mirrors = Pairs(p, "mirrors");
            irqSources = Pairs(p, "irq_sources");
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
            foreach(var m in mirrors) BSet(m.Item1, BGet(m.Item2));
        }

        void UpdateIrq()
        {
            if(model == "host")
            {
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
            Connections[0].Set(lvl);
        }

        // ---- timer ----------------------------------------------------------------
        bool TimerPeriodic => Bound("periodic") ? Get("periodic") != 0 : periodicDefault;

        void TimerTick()
        {
            lock(locker)
            {
                if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} timer period elapsed");
                if(Bound("irq_flag"))
                {
                    values[bind[R("irq_flag")].Reg1 - 1] |= bind[R("irq_flag")].Mask;
                }
                if(!TimerPeriodic)
                {
                    timer.Enabled = false;
                    running = false;
                    expired = true;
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
            if(Hit("start", idx, val, bm))
            {
                var addr = WVal("addr", idx, val);
                var rd = WVal("read_dir", idx, val) != 0;
                var r = Bridge.Call(PeriphName, $"\"op\":\"start\",\"addr\":{addr},\"read\":{(rd ? "true" : "false")}");
                Set("nack", Ack(r) ? 0u : 1u);
                any = true;
            }
            if(Hit("write", idx, val, bm))
            {
                var r = Bridge.Call(PeriphName, $"\"op\":\"write\",\"data\":{WVal("tx_data", idx, val) & 0xFF}");
                Set("nack", Ack(r) ? 0u : 1u);
                any = true;
            }
            if(Hit("read", idx, val, bm))
            {
                var r = Bridge.Call(PeriphName, "\"op\":\"read\"");
                Set("rx_data", (uint)Num(r, "data", 0xFF));
                any = true;
            }
            if(Hit("stop", idx, val, bm))
            {
                Bridge.Call(PeriphName, "\"op\":\"stop\"");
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
            if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} OUT 0x{gpioOut:x8} -> 0x{nv:x8}");
            gpioOut = nv;
            Bridge.Call(PeriphName, $"\"op\":\"out\",\"value\":{nv}");
        }

        // ---- host model ----------------------------------------------------------
        void HostApply(JsonElement? r)
        {
            if(!r.HasValue || !r.Value.TryGetProperty("irq", out var v)) return;
            var lv = (uint)v.GetInt64();
            for(var i = 0; i < Math.Max(nirqs, 1); i++)
            {
                if((((lv ^ hostIrq) >> i) & 1) != 0) Connections[i].Set(((lv >> i) & 1) != 0);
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
        int Find(long off) => regs.FindIndex(r => r.Offset == off);

        uint Read(long off, int size)
        {
            lock(locker)
            {
                if(model == "host")
                {
                    var r = Bridge.Call(PeriphName, $"\"op\":\"rd\",\"off\":{off},\"size\":{size}");
                    HostApply(r);
                    var hv = (uint)Num(r, "value", 0);
                    if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} R +0x{off:x3} = 0x{hv:x8} (host)");
                    return hv;
                }
                var idx = Find(off & ~3L);
                if(idx < 0)
                {
                    this.Log(LogLevel.Warning, "read of unmodelled offset 0x{0:X}", off);
                    if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} R +0x{off:x3} ?? (unmodelled)");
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
                if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} R {regs[idx].Name,-10} = 0x{v:x8}");
                v >>= (int)(off & 3) * 8;
                return size == 4 ? v : v & ((1u << (size * 8)) - 1);
            }
        }

        void Write(long off, uint val0, int size)
        {
            lock(locker)
            {
                if(model == "host")
                {
                    if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} W +0x{off:x3} <- 0x{val0:x8} (host)");
                    HostApply(Bridge.Call(PeriphName, $"\"op\":\"wr\",\"off\":{off},\"size\":{size},\"value\":{val0}"));
                    return;
                }
                var idx = Find(off & ~3L);
                var shift = (int)(off & 3) * 8;
                var bm = (size == 4 ? 0xFFFFFFFFu : ((1u << (size * 8)) - 1)) << shift;
                var val = val0 << shift;
                if(idx < 0)
                {
                    this.Log(LogLevel.Warning, "write of unmodelled offset 0x{0:X} <- 0x{1:X}", off, val0);
                    if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} W +0x{off:x3} ?? <- 0x{val0:x8} (unmodelled)");
                    return;
                }
                var r = regs[idx];
                if(trace) Console.Error.WriteLine($"[chipemu] {PeriphName} W {r.Name,-10} <- 0x{val:x8}");
                if((r.Flags & 1) != 0) return;
                var old = values[idx];
                var wm = r.WMask & bm;
                values[idx] = (old & ~wm) | (val & wm);
                values[idx] &= ~(val & r.W1C & bm);
                values[idx] &= ~(~val & r.W0C & bm);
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
                for(var i = 0; i < regs.Count; i++) values[i] = regs[i].ResetValue;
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
                foreach(var c in Connections.Values) c.Unset();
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
        List<Tuple<Bind, Bind>> mirrors, irqSources;
        readonly Queue<byte> rxFifo = new Queue<byte>();
        readonly LimitTimer timer;
        uint gpioOut, hostIrq;
        readonly List<byte> mmcRx = new List<byte>();
        readonly List<byte> mmcTx = new List<byte>();
        int mmcRxPos, mmcTxExpect;
    }
}
