/*
 * eac runtime for QEMU: one table-driven device that implements the
 * behaviour templates (generic / uart / timer / gpio / i2c / spi / mmc),
 * plus the "host" model whose registers are answered by a Python object.
 *
 * Each peripheral is described by a CEPeriphDesc: a register table plus
 * "role bindings" that say which register field plays which part
 * (e.g. role TX_DATA = UART0.DR[7:0]). The generator fills these tables
 * from chip.yaml.
 *
 * Set EAC_TRACE=1 in the environment to log every register access.
 * Set EAC_TRACE_FILE=<path> to record every access, interrupt line
 * change and GPIO output change as JSON lines (input for `eac cosim`).
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#include "qemu/osdep.h"
#include "sysemu/runstate.h"
#include "qemu/log.h"
#include "qemu/error-report.h"
#include "qemu/module.h"
#include "qemu/host-utils.h"
#include "qapi/error.h"
#include "qapi/qmp/qlist.h"
#include "qapi/qmp/qnum.h"
#include "qapi/qmp/qobject.h"
#include "hw/irq.h"
#include "hw/ptimer.h"
#include "hw/qdev-properties.h"
#include "hw/qdev-properties-system.h"
#include "chardev/char-fe.h"
#include "sysemu/sysemu.h"
#include "qemu/timer.h"
#include "eac.h"

#define CE_RXFIFO 16

struct CEPeriphState {
    SysBusDevice parent_obj;

    MemoryRegion iomem;
    qemu_irq lines[CE_MAX_IRQS]; /* output lines; built-in models use 0 */
    uint32_t host_irq;          /* host model: current line levels  */
    CharBackend chr;

    const CEPeriphDesc *d;
    uint32_t *regs;
    bool por_done;              /* first reset was power-on; later ones keep CE_KEEP regs */
    bool cause_pending;         /* this block requested the system reset in progress */

    /* uart */
    uint8_t rxfifo[CE_RXFIFO];
    int rx_head;
    int rx_count;

    /* timer */
    ptimer_state *timer;
    bool running;
    bool expired;       /* one-shot period ended; stays stopped until re-armed */
    uint32_t tfreq;

    /* gpio */
    uint32_t gpio_out;

    /* mmc */
    GByteArray *mmc_rx;
    guint mmc_rx_pos;
    GByteArray *mmc_tx;
    uint32_t mmc_tx_expect;

    /* ns16550 */
    uint8_t ns_ier, ns_lcr, ns_mcr, ns_scr, ns_dll, ns_dlm, ns_fcr;
    bool ns_thre_pend;  /* THR-empty interrupt pending (cleared by IIR read / THR write) */

    bool lvl[CE_MAX_IRQS];  /* current output levels (for recording) */
    bool gate_warned;
};

/* every eac peripheral by name (clock gates read other blocks) */
static GHashTable *ce_all;

static int ce_trace = -1;

static bool tracing(void)
{
    if (ce_trace < 0) {
        const char *e = getenv("EAC_TRACE");
        ce_trace = e && *e && strcmp(e, "0") != 0;
    }
    return ce_trace;
}

/* ---- recording for `eac cosim` ----------------------------------- */

static FILE *ce_rec_f;
static int ce_rec_state = -1;

static bool recording(void)
{
    if (ce_rec_state < 0) {
        const char *p = getenv("EAC_TRACE_FILE");
        ce_rec_f = p && *p ? fopen(p, "a") : NULL;
        if (ce_rec_f) {
            setvbuf(ce_rec_f, NULL, _IOLBF, 0);
        }
        ce_rec_state = ce_rec_f != NULL;
    }
    return ce_rec_state;
}

static void G_GNUC_PRINTF(1, 2) ce_rec(const char *fmt, ...)
{
    va_list ap;
    if (!recording()) {
        return;
    }
    fprintf(ce_rec_f, "{\"ns\":%" PRId64 ",",
            qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL));
    va_start(ap, fmt);
    vfprintf(ce_rec_f, fmt, ap);
    va_end(ap);
    fputs("}\n", ce_rec_f);
}

static void ce_set_line(CEPeriphState *s, int i, bool lvl)
{
    if (s->lvl[i] != lvl) {
        s->lvl[i] = lvl;
        ce_rec("\"t\":\"i\",\"p\":\"%s\",\"l\":%d,\"v\":%d", s->d->name, i, lvl);
    }
    qemu_set_irq(s->lines[i], lvl);
}

/* ---- role / field helpers ------------------------------------------ */

static inline bool bound(CEPeriphState *s, CERole r)
{
    return s->d->bind[r].reg1 > 0;
}

static inline int breg(CEPeriphState *s, CERole r)
{
    return s->d->bind[r].reg1 - 1;
}

static inline bool role_in(CEPeriphState *s, CERole r, int idx)
{
    return bound(s, r) && breg(s, r) == idx;
}

/* field value of a binding; an inverted (one-bit) binding reads 1 when the
 * bit is 0 and stores !v */
static uint32_t bget(CEPeriphState *s, const CEBind *b)
{
    uint32_t v;
    if (b->reg1 <= 0 || !b->mask) {
        return 0;
    }
    v = (s->regs[b->reg1 - 1] & b->mask) >> ctz32(b->mask);
    return b->inv ? !v : v;
}

static void bset(CEPeriphState *s, const CEBind *b, uint32_t v)
{
    if (b->reg1 <= 0 || !b->mask) {
        return;
    }
    if (b->inv) {
        v = !(v & 1);
    }
    s->regs[b->reg1 - 1] = (s->regs[b->reg1 - 1] & ~b->mask) |
                           ((v << ctz32(b->mask)) & b->mask);
}

static uint32_t fget(CEPeriphState *s, CERole r)
{
    return bound(s, r) ? bget(s, &s->d->bind[r]) : 0;
}

static void fset(CEPeriphState *s, CERole r, uint32_t v)
{
    if (bound(s, r)) {
        bset(s, &s->d->bind[r], v);
    }
}

/* live status that does not depend on which register is read:
 * always-ready flags, never-busy flags, mirrors, UART RX level */
static void ce_refresh(CEPeriphState *s)
{
    if (bound(s, CE_R_TX_READY)) {
        fset(s, CE_R_TX_READY, ~0u);
    }
    if (bound(s, CE_R_BUSY)) {
        fset(s, CE_R_BUSY, 0);
    }
    if (s->d->model == CE_UART && bound(s, CE_R_RX_VALID)) {
        fset(s, CE_R_RX_VALID, s->rx_count > 0);
    }
    for (int i = 0; i < s->d->nmirrors; i++) {
        const CEMirror *m = &s->d->mirrors[i];
        uint32_t v = bget(s, &m->src);
        if (m->and_en.reg1 > 0 && !bget(s, &m->and_en)) {
            v = 0;
        }
        bset(s, &m->dst, v);
    }
}

/* value of a role's field taken from a just-written value if it lives in
 * the written register, else from storage */
static uint32_t wval(CEPeriphState *s, CERole r, int idx, uint32_t val)
{
    uint32_t m;
    if (!role_in(s, r, idx)) {
        return fget(s, r);
    }
    m = s->d->bind[r].mask;
    return s->d->bind[r].inv ? !(val & m) : (val & m) >> ctz32(m);
}

/* trigger bit(s) of role r written as 1 in this access */
static bool role_hit(CEPeriphState *s, CERole r, int idx, uint32_t val,
                     uint32_t bm)
{
    return role_in(s, r, idx) && (val & bm & s->d->bind[r].mask);
}

static bool reg_in_bank(CEPeriphState *s, const CEReg *r)
{
    if (r->bank_reg1 <= 0) {
        return true;
    }
    return ((s->regs[r->bank_reg1 - 1] & r->bank_mask) != 0) == r->bank_want;
}

/* register answering an access at `off`: registers may share an offset when
 * they are a read-only/write-only pair or sit in exclusive banks */
static int find_reg(CEPeriphState *s, hwaddr off, bool write)
{
    int any = -1;
    for (int i = 0; i < s->d->nregs; i++) {
        const CEReg *r = &s->d->regs[i];
        if (r->offset != off || !reg_in_bank(s, r)) {
            continue;
        }
        if (write ? !(r->flags & CE_ACC_RO) : !(r->flags & CE_ACC_WO)) {
            return i;
        }
        if (any < 0) {
            any = i;
        }
    }
    return any;
}

static char *hex_encode(const uint8_t *p, size_t n)
{
    static const char hx[] = "0123456789abcdef";
    char *out = g_malloc(n * 2 + 1);
    for (size_t i = 0; i < n; i++) {
        out[2 * i] = hx[p[i] >> 4];
        out[2 * i + 1] = hx[p[i] & 15];
    }
    out[n * 2] = 0;
    return out;
}

static void hex_decode_into(GByteArray *ba, const char *hex)
{
    size_t n = strlen(hex) / 2;
    for (size_t i = 0; i < n; i++) {
        char b[3] = { hex[2 * i], hex[2 * i + 1], 0 };
        uint8_t v = strtoul(b, NULL, 16);
        g_byte_array_append(ba, &v, 1);
    }
}

/* ---- interrupts ------------------------------------------------------ */

static uint8_t ce_ns_iir(CEPeriphState *s);

static void ce_update_irq(CEPeriphState *s)
{
    bool lvl = false;
    bool en;

    if (s->d->model == CE_HOST) {
        return;     /* the Python model drives its own lines */
    }
    if (s->d->model == CE_NS16550) {
        ce_set_line(s, 0, !(ce_ns_iir(s) & 1));
        return;
    }
    ce_refresh(s);
    en = bound(s, CE_R_IRQ_EN) ? fget(s, CE_R_IRQ_EN) != 0 : false;

    switch (s->d->model) {
    case CE_UART:
        lvl = (fget(s, CE_R_RX_IRQ_EN) && s->rx_count > 0) ||
              fget(s, CE_R_TX_IRQ_EN);
        break;
    case CE_TIMER:
        if (!bound(s, CE_R_IRQ_EN)) {
            en = true;
        }
        lvl = fget(s, CE_R_IRQ_FLAG) && en;
        break;
    case CE_I2C:
    case CE_SPI:
        lvl = fget(s, CE_R_DONE) && en;
        break;
    case CE_MMC:
        lvl = (fget(s, CE_R_CMD_DONE) || fget(s, CE_R_XFER_DONE)) && en;
        break;
    default:
        break;
    }
    for (int i = 0; i < s->d->nirqsrc && !lvl; i++) {
        lvl = bget(s, &s->d->irqsrc[i].flag) && bget(s, &s->d->irqsrc[i].en);
    }
    ce_set_line(s, 0, lvl);
}

/* ---- host model -------------------------------------------------------- */

static GHashTable *ce_hosts;    /* name -> CEPeriphState (host models) */

static void ce_host_apply(CEPeriphState *s, QDict *r)
{
    uint32_t lv;

    if (!r || !qdict_haskey(r, "irq")) {
        return;
    }
    lv = qdict_get_try_int(r, "irq", 0);
    for (int i = 0; i < MAX(s->d->nirqs, 1); i++) {
        if (((lv ^ s->host_irq) >> i) & 1) {
            ce_set_line(s, i, (lv >> i) & 1);
        }
    }
    s->host_irq = lv;
}

void eac_host_poll(const char *name)
{
    CEPeriphState *s = ce_hosts ? g_hash_table_lookup(ce_hosts, name) : NULL;
    QDict *r;

    if (!s) {
        warn_report("eac: host event for unknown host model '%s'", name);
        return;
    }
    r = eac_bridge_call(s->d->name, "\"op\":\"irq\"");
    ce_host_apply(s, r);
    qobject_unref(r);
}

static uint64_t ce_host_read(CEPeriphState *s, hwaddr off, unsigned size)
{
    QDict *r = eac_bridge_call(s->d->name, "\"op\":\"rd\",\"off\":%u,"
                                   "\"size\":%u", (unsigned)off, size);
    uint64_t v = 0;

    if (!r) {
        qemu_log_mask(LOG_UNIMP, "eac %s: host model has no bridge; read "
                      "0x%" HWADDR_PRIx " returns 0\n", s->d->name, off);
        if (tracing()) {
            fprintf(stderr, "[eac] %s R +0x%03" HWADDR_PRIx " ?? (no host "
                    "model)\n", s->d->name, off);
        }
        return 0;
    }
    v = (uint32_t)qdict_get_try_int(r, "value", 0);
    ce_host_apply(s, r);
    qobject_unref(r);
    if (tracing()) {
        fprintf(stderr, "[eac] %s R +0x%03" HWADDR_PRIx " = 0x%08x (host)\n",
                s->d->name, off, (uint32_t)v);
    }
    return v;
}

static void ce_host_write(CEPeriphState *s, hwaddr off, uint64_t val,
                          unsigned size)
{
    QDict *r = eac_bridge_call(s->d->name, "\"op\":\"wr\",\"off\":%u,"
                                   "\"size\":%u,\"value\":%u", (unsigned)off,
                                   size, (uint32_t)val);
    if (tracing()) {
        fprintf(stderr, "[eac] %s W +0x%03" HWADDR_PRIx " <- 0x%08x (host)\n",
                s->d->name, off, (uint32_t)val);
    }
    if (!r) {
        qemu_log_mask(LOG_UNIMP, "eac %s: host model has no bridge; write "
                      "0x%" HWADDR_PRIx " dropped\n", s->d->name, off);
        return;
    }
    ce_host_apply(s, r);
    qobject_unref(r);
}

/* ---- uart ------------------------------------------------------------ */

static int ce_uart_can_rx(void *opaque)
{
    CEPeriphState *s = opaque;
    return CE_RXFIFO - s->rx_count;
}

static void ce_uart_rx(void *opaque, const uint8_t *buf, int size)
{
    CEPeriphState *s = opaque;
    for (int i = 0; i < size && s->rx_count < CE_RXFIFO; i++) {
        s->rxfifo[(s->rx_head + s->rx_count) % CE_RXFIFO] = buf[i];
        s->rx_count++;
    }
    ce_update_irq(s);
}

/* ---- ns16550 ----------------------------------------------------------- *
 * 16550-compatible UART. Register n is at offset n << reg_shift. TX completes
 * at once (THR/FIFO always empty), RX uses the 16-byte FIFO above. IIR
 * priorities: line status (never: no errors), RX data (FIFO at trigger
 * level), character timeout (FIFO below trigger: reported at once, silicon
 * waits 4 character times), THR empty, modem status (not modelled). */

static int ce_ns_trigger(CEPeriphState *s)
{
    static const int lv[4] = { 1, 4, 8, 14 };
    return (s->ns_fcr & 1) ? lv[s->ns_fcr >> 6] : 1;
}

static uint8_t ce_ns_iir(CEPeriphState *s)
{
    uint8_t fifo = (s->ns_fcr & 1) ? 0xC0 : 0x00;
    if ((s->ns_ier & 1) && s->rx_count >= ce_ns_trigger(s)) {
        return fifo | 0x04;
    }
    if ((s->ns_ier & 1) && s->rx_count > 0) {
        return fifo | 0x0C;
    }
    if ((s->ns_ier & 2) && s->ns_thre_pend) {
        return fifo | 0x02;
    }
    return fifo | 0x01;
}

static const char *ce_ns_name(CEPeriphState *s, int n, bool write)
{
    static const char *const rd[8] = { "RBR", "IER", "IIR", "LCR", "MCR", "LSR", "MSR", "SCR" };
    static const char *const wr[8] = { "THR", "IER", "FCR", "LCR", "MCR", "LSR", "MSR", "SCR" };
    if ((s->ns_lcr & 0x80) && n < 2) {
        return n ? "DLM" : "DLL";
    }
    return write ? wr[n & 7] : rd[n & 7];
}

static uint32_t ce_ns_read(CEPeriphState *s, hwaddr off)
{
    int n = off >> s->d->reg_shift;
    bool dlab = s->ns_lcr & 0x80;
    uint32_t v = 0;

    if (off & ((1u << s->d->reg_shift) - 1)) {
        return 0;
    }
    switch (n) {
    case 0:
        if (dlab) {
            v = s->ns_dll;
        } else if (s->rx_count) {
            v = s->rxfifo[s->rx_head];
            s->rx_head = (s->rx_head + 1) % CE_RXFIFO;
            s->rx_count--;
            qemu_chr_fe_accept_input(&s->chr);
        }
        break;
    case 1: v = dlab ? s->ns_dlm : s->ns_ier; break;
    case 2:
        v = ce_ns_iir(s);
        if ((v & 0x0F) == 0x02) {
            s->ns_thre_pend = false;        /* reading IIR clears THRE */
        }
        break;
    case 3: v = s->ns_lcr; break;
    case 4: v = s->ns_mcr; break;
    case 5: v = (s->rx_count ? 0x01 : 0) | 0x60; break;
    case 6: v = 0; break;
    case 7: v = s->ns_scr; break;
    default: break;
    }
    if (tracing()) {
        fprintf(stderr, "[eac] %s R %-10s = 0x%08x\n", s->d->name,
                ce_ns_name(s, n, false), v);
    }
    ce_update_irq(s);
    return v;
}

static void ce_ns_write(CEPeriphState *s, hwaddr off, uint32_t v)
{
    int n = off >> s->d->reg_shift;
    bool dlab = s->ns_lcr & 0x80;
    uint8_t c = v & 0xff;

    if (off & ((1u << s->d->reg_shift) - 1)) {
        return;
    }
    if (tracing()) {
        fprintf(stderr, "[eac] %s W %-10s <- 0x%08x\n", s->d->name,
                ce_ns_name(s, n, true), v);
    }
    switch (n) {
    case 0:
        if (dlab) {
            s->ns_dll = c;
        } else {
            qemu_chr_fe_write_all(&s->chr, &c, 1);
            s->ns_thre_pend = true;         /* sent at once: THR empty again */
        }
        break;
    case 1:
        if (dlab) {
            s->ns_dlm = c;
        } else {
            if ((c & 2) && !(s->ns_ier & 2)) {
                s->ns_thre_pend = true;     /* enabling ETBEI with THR empty */
            }
            s->ns_ier = c & 0x0F;
        }
        break;
    case 2:
        s->ns_fcr = c & 0xC1;
        if (c & 2) {
            s->rx_head = s->rx_count = 0;
            qemu_chr_fe_accept_input(&s->chr);
        }
        break;
    case 3: s->ns_lcr = c; break;
    case 4: s->ns_mcr = c & 0x1F; break;
    case 7: s->ns_scr = c; break;
    default: break;
    }
    ce_update_irq(s);
}

/* ---- timer ----------------------------------------------------------- */

static bool ce_timer_periodic(CEPeriphState *s)
{
    return bound(s, CE_R_PERIODIC) ? fget(s, CE_R_PERIODIC) != 0
                                   : s->d->periodic_default;
}

static void ce_timer_tick(void *opaque)
{
    CEPeriphState *s = opaque;
    if (bound(s, CE_R_IRQ_FLAG)) {
        s->regs[breg(s, CE_R_IRQ_FLAG)] |= s->d->bind[CE_R_IRQ_FLAG].mask;
    }
    if (!ce_timer_periodic(s)) {
        s->running = false;
        s->expired = true;
        if (s->d->oneshot_clears_enable) {
            fset(s, CE_R_ENABLE, 0);
        }
    }
    ce_update_irq(s);
}

static void ce_timer_sync(CEPeriphState *s, bool load_written)
{
    bool en = bound(s, CE_R_ENABLE) ? fget(s, CE_R_ENABLE) != 0 : true;
    uint32_t load = fget(s, CE_R_LOAD);
    uint32_t hz = s->d->clock_hz ? s->d->clock_hz : 1000000;

    if (bound(s, CE_R_PRESCALE)) {
        hz = hz / ((uint64_t)fget(s, CE_R_PRESCALE) + 1);
    }
    ptimer_transaction_begin(s->timer);
    if (hz && hz != s->tfreq) {
        ptimer_set_freq(s->timer, hz);
        s->tfreq = hz;
    }
    if (load_written) {
        ptimer_set_limit(s->timer, load, 1);
    }
    if (!en) {
        s->expired = false;     /* enable 1 -> 0 -> 1 re-arms a one-shot */
    }
    if (en && !s->running && !s->expired && load) {
        ptimer_set_limit(s->timer, load, 1);
        ptimer_run(s->timer, !ce_timer_periodic(s));
        s->running = true;
    } else if (!en && s->running) {
        ptimer_stop(s->timer);
        s->running = false;
    }
    ptimer_transaction_commit(s->timer);
}

static uint32_t ce_timer_count(CEPeriphState *s)
{
    uint32_t c = s->running ? ptimer_get_count(s->timer) : 0;
    if (s->d->count_up) {
        return fget(s, CE_R_LOAD) - c;
    }
    return c;
}

/* ---- gpio ------------------------------------------------------------ */

static void ce_gpio_publish(CEPeriphState *s, uint32_t nv)
{
    if (nv == s->gpio_out) {
        return;
    }
    if (tracing()) {
        fprintf(stderr, "[eac] %s OUT 0x%08x -> 0x%08x\n", s->d->name,
                s->gpio_out, nv);
    }
    s->gpio_out = nv;
    ce_rec("\"t\":\"o\",\"p\":\"%s\",\"v\":%u", s->d->name, nv);
    if (eac_bridge_present()) {
        QDict *r = eac_bridge_call(s->d->name, "\"op\":\"out\","
                                       "\"value\":%u", nv);
        qobject_unref(r);
    }
}

/* ---- i2c ------------------------------------------------------------- */

static bool ce_bridge_ack(QDict *r)
{
    return r && qdict_get_try_bool(r, "ack", false);
}

static void ce_i2c_write(CEPeriphState *s, int idx, uint32_t val, uint32_t bm)
{
    bool any = false;
    QDict *r;

    bool addr_phase = false;

    if (bound(s, CE_R_ENABLE) && !fget(s, CE_R_ENABLE)) {
        return;                 /* core disabled: commands are ignored */
    }
    if (role_hit(s, CE_R_START, idx, val, bm)) {
        uint32_t addr = wval(s, CE_R_ADDR, idx, val);
        bool rd = wval(s, CE_R_READ_DIR, idx, val) != 0;
        if (s->d->address_in_tx) {
            /* START + WRITE: the TX byte is the address byte (OpenCores I2C) */
            uint32_t b = wval(s, CE_R_TX_DATA, idx, val) & 0xff;
            addr = b >> 1;
            rd = b & 1;
            addr_phase = true;
        }
        r = eac_bridge_call(s->d->name, "\"op\":\"start\",\"addr\":%u,"
                                "\"read\":%s", addr, rd ? "true" : "false");
        fset(s, CE_R_NACK, !ce_bridge_ack(r));
        fset(s, CE_R_BUS_BUSY, 1);
        qobject_unref(r);
        any = true;
    }
    if (role_hit(s, CE_R_WRITE, idx, val, bm) && !addr_phase) {
        uint32_t b = wval(s, CE_R_TX_DATA, idx, val) & 0xff;
        r = eac_bridge_call(s->d->name, "\"op\":\"write\",\"data\":%u", b);
        fset(s, CE_R_NACK, !ce_bridge_ack(r));
        qobject_unref(r);
        any = true;
    }
    if (role_hit(s, CE_R_READ, idx, val, bm)) {
        r = eac_bridge_call(s->d->name, "\"op\":\"read\"");
        fset(s, CE_R_RX_DATA, r ? qdict_get_try_int(r, "data", 0xff) : 0xff);
        qobject_unref(r);
        if (s->d->read_sets_nack) {
            fset(s, CE_R_NACK, wval(s, CE_R_SEND_NACK, idx, val) & 1);
        }
        any = true;
    }
    if (role_hit(s, CE_R_STOP, idx, val, bm)) {
        r = eac_bridge_call(s->d->name, "\"op\":\"stop\"");
        qobject_unref(r);
        fset(s, CE_R_BUS_BUSY, 0);
        if (s->d->stop_clears_nack) {
            fset(s, CE_R_NACK, 0);
        }
        any = true;
    }
    if (any) {
        fset(s, CE_R_DONE, 1);
    }
}

/* ---- spi ------------------------------------------------------------- */

static void ce_spi_write(CEPeriphState *s, int idx, uint32_t old,
                         uint32_t val, uint32_t bm)
{
    QDict *r;

    if (role_in(s, CE_R_CS, idx)) {
        uint32_t m = s->d->bind[CE_R_CS].mask;
        if ((old ^ s->regs[idx]) & m) {
            r = eac_bridge_call(s->d->name, "\"op\":\"cs\",\"value\":%u",
                                    fget(s, CE_R_CS));
            qobject_unref(r);
        }
    }
    if (role_in(s, CE_R_TX_DATA, idx) &&
        (bm & s->d->bind[CE_R_TX_DATA].mask)) {
        uint32_t tx = wval(s, CE_R_TX_DATA, idx, val);
        uint32_t rx = 0xff;
        r = eac_bridge_call(s->d->name, "\"op\":\"xfer\",\"data\":%u", tx);
        if (r) {
            rx = qdict_get_try_int(r, "data", 0xff);
        }
        qobject_unref(r);
        fset(s, CE_R_RX_DATA, rx);
        fset(s, CE_R_RX_VALID, 1);
        fset(s, CE_R_DONE, 1);
    }
}

/* ---- mmc ------------------------------------------------------------- */

static void ce_mmc_write(CEPeriphState *s, int idx, uint32_t val, uint32_t bm)
{
    bool fire = bound(s, CE_R_CMD_TRIGGER)
                    ? role_hit(s, CE_R_CMD_TRIGGER, idx, val, bm)
                    : role_in(s, CE_R_CMD_INDEX, idx);

    if (fire) {
        uint32_t cmd = wval(s, CE_R_CMD_INDEX, idx, val);
        uint32_t arg = fget(s, CE_R_ARG);
        QDict *r = eac_bridge_call(s->d->name, "\"op\":\"cmd\","
                                       "\"index\":%u,\"arg\":%u", cmd, arg);
        static const CERole resp[4] = { CE_R_RESP0, CE_R_RESP1, CE_R_RESP2,
                                        CE_R_RESP3 };

        g_byte_array_set_size(s->mmc_rx, 0);
        s->mmc_rx_pos = 0;
        g_byte_array_set_size(s->mmc_tx, 0);
        s->mmc_tx_expect = 0;
        for (int i = 0; i < 4; i++) {
            fset(s, resp[i], 0);
        }
        fset(s, CE_R_XFER_DONE, 0);

        if (!r || qdict_get_try_bool(r, "error", false)) {
            fset(s, CE_R_ERROR, 1);
        } else {
            QList *rl = qdict_haskey(r, "resp") ? qdict_get_qlist(r, "resp")
                                                : NULL;
            const char *data = qdict_get_try_str(r, "data");
            int i = 0;
            if (rl) {
                QListEntry *e;
                QLIST_FOREACH_ENTRY(rl, e) {
                    QNum *n = qobject_to(QNum, qlist_entry_obj(e));
                    uint64_t v = 0;
                    if (i < 4 && n && qnum_get_try_uint(n, &v)) {
                        fset(s, resp[i], v);
                    }
                    i++;
                }
            }
            if (data && *data) {
                hex_decode_into(s->mmc_rx, data);
            }
            s->mmc_tx_expect = qdict_get_try_int(r, "write_len", 0);
        }
        qobject_unref(r);
        fset(s, CE_R_CMD_DONE, 1);
    }

    if (role_in(s, CE_R_DATA, idx) && s->mmc_tx_expect && !fire) {
        uint8_t le[4] = { val, val >> 8, val >> 16, val >> 24 };
        g_byte_array_append(s->mmc_tx, le, 4);
        if (s->mmc_tx->len >= s->mmc_tx_expect) {
            g_autofree char *hex = hex_encode(s->mmc_tx->data,
                                              s->mmc_tx_expect);
            QDict *r = eac_bridge_call(s->d->name, "\"op\":\"write_data\","
                                           "\"data\":\"%s\"", hex);
            if (!r || qdict_get_try_bool(r, "error", false)) {
                fset(s, CE_R_ERROR, 1);
            }
            qobject_unref(r);
            s->mmc_tx_expect = 0;
            g_byte_array_set_size(s->mmc_tx, 0);
            fset(s, CE_R_XFER_DONE, 1);
        }
    }
}

/* ---- MMIO ------------------------------------------------------------ */

static uint64_t ce_read_inner(CEPeriphState *s, hwaddr off, unsigned size)
{
    hwaddr aligned = off & ~3ULL;
    int idx;
    uint32_t v;

    if (s->d->model == CE_HOST) {
        return ce_host_read(s, off, size);
    }
    if (s->d->model == CE_NS16550) {
        return ce_ns_read(s, off);
    }
    idx = find_reg(s, aligned, false);
    if (idx < 0) {
        qemu_log_mask(LOG_UNIMP, "eac %s: read of unmodelled offset "
                      "0x%" HWADDR_PRIx "\n", s->d->name, off);
        if (tracing()) {
            fprintf(stderr, "[eac] %s R +0x%03" HWADDR_PRIx " ?? (unmodelled)\n",
                    s->d->name, off);
        }
        return 0;
    }

    /* live status overlays */
    ce_refresh(s);
    switch (s->d->model) {
    case CE_TIMER:
        if (role_in(s, CE_R_COUNT, idx)) {
            fset(s, CE_R_COUNT, ce_timer_count(s));
        }
        break;
    case CE_GPIO:
        if (role_in(s, CE_R_IN, idx) && eac_bridge_present()) {
            QDict *r = eac_bridge_call(s->d->name, "\"op\":\"read_in\"");
            if (r) {
                fset(s, CE_R_IN, qdict_get_try_int(r, "value", 0));
            }
            qobject_unref(r);
        }
        break;
    case CE_MMC:
        if (role_in(s, CE_R_DATA_READY, idx)) {
            fset(s, CE_R_DATA_READY, s->mmc_rx_pos < s->mmc_rx->len);
        }
        break;
    default:
        break;
    }

    v = s->regs[idx];

    /* read side effects */
    switch (s->d->model) {
    case CE_UART:
        if (role_in(s, CE_R_RX_DATA, idx)) {
            uint32_t m = s->d->bind[CE_R_RX_DATA].mask;
            uint8_t c = 0;
            if (s->rx_count) {
                c = s->rxfifo[s->rx_head];
                s->rx_head = (s->rx_head + 1) % CE_RXFIFO;
                s->rx_count--;
            }
            v = (v & ~m) | (((uint32_t)c << ctz32(m)) & m);
            qemu_chr_fe_accept_input(&s->chr);
            ce_update_irq(s);
        }
        break;
    case CE_SPI:
        if (role_in(s, CE_R_RX_DATA, idx)) {
            fset(s, CE_R_RX_VALID, 0);
        }
        break;
    case CE_MMC:
        if (role_in(s, CE_R_DATA, idx)) {
            uint8_t b[4] = { 0 };
            for (int i = 0; i < 4 && s->mmc_rx_pos < s->mmc_rx->len; i++) {
                b[i] = s->mmc_rx->data[s->mmc_rx_pos++];
            }
            v = b[0] | (b[1] << 8) | (b[2] << 16) | ((uint32_t)b[3] << 24);
            if (s->mmc_rx->len && s->mmc_rx_pos >= s->mmc_rx->len) {
                fset(s, CE_R_XFER_DONE, 1);
                ce_update_irq(s);
            }
        }
        break;
    default:
        break;
    }

    if (s->d->regs[idx].flags & CE_ACC_WO) {
        v = 0;
    }
    if (tracing()) {
        fprintf(stderr, "[eac] %s R %-10s = 0x%08x\n", s->d->name,
                s->d->regs[idx].name, v);
    }
    v >>= (off & 3) * 8;
    return size == 4 ? v : (v & ((1u << (size * 8)) - 1));
}

static void ce_write_inner(CEPeriphState *s, hwaddr off, uint64_t val64,
                           unsigned size)
{
    hwaddr aligned = off & ~3ULL;
    int idx;
    unsigned shift = (off & 3) * 8;
    uint32_t bm = (size == 4 ? 0xffffffffu : ((1u << (size * 8)) - 1)) << shift;
    uint32_t val = (uint32_t)val64 << shift;
    const CEReg *r;
    uint32_t old, wm;

    if (s->d->model == CE_HOST) {
        ce_host_write(s, off, val64, size);
        return;
    }
    if (s->d->model == CE_NS16550) {
        ce_ns_write(s, off, (uint32_t)val64);
        return;
    }
    idx = find_reg(s, aligned, true);
    if (idx < 0) {
        qemu_log_mask(LOG_UNIMP, "eac %s: write of unmodelled offset "
                      "0x%" HWADDR_PRIx "\n", s->d->name, off);
        if (tracing()) {
            fprintf(stderr, "[eac] %s W +0x%03" HWADDR_PRIx " ?? <- 0x%08x"
                    " (unmodelled)\n", s->d->name, off, (uint32_t)val64);
        }
        return;
    }
    r = &s->d->regs[idx];
    if (tracing()) {
        fprintf(stderr, "[eac] %s W %-10s <- 0x%08x\n", s->d->name,
                r->name, val);
    }
    if (r->flags & CE_ACC_RO) {
        return;
    }

    old = s->regs[idx];
    wm = r->wmask & bm;
    s->regs[idx] = (old & ~wm) | (val & wm);
    s->regs[idx] &= ~(val & r->w1c & bm);
    s->regs[idx] &= ~(~val & r->w0c & bm);
    for (int i = 0; i < s->d->nclears; i++) {
        const CEClear *c = &s->d->clears[i];
        if (c->src.reg1 - 1 == idx && (c->any_write || (val & bm & c->src.mask))) {
            s->regs[c->dst.reg1 - 1] &= ~c->dst.mask;
        }
    }
    if (s->d->sysreset.reg1 - 1 == idx &&
        (s->d->sysreset_keyed ? (bm == 0xffffffffu && val == s->d->sysreset_key)
                              : (val & bm & s->d->sysreset.mask) != 0)) {
        if (tracing()) {
            fprintf(stderr, "[eac] %s %s: system reset requested\n", s->d->name, r->name);
        }
        s->cause_pending = s->d->reset_cause.reg1 != 0;
        ce_rec("\"t\":\"x\",\"p\":\"%s\"", s->d->name);   /* system reset (eac cosim) */
        qemu_system_reset_request(SHUTDOWN_CAUSE_GUEST_RESET);
    }

    switch (s->d->model) {
    case CE_UART:
        if (role_in(s, CE_R_TX_DATA, idx) &&
            (bm & s->d->bind[CE_R_TX_DATA].mask)) {
            uint8_t c = wval(s, CE_R_TX_DATA, idx, val);
            qemu_chr_fe_write_all(&s->chr, &c, 1);
        }
        break;
    case CE_TIMER:
        if (role_in(s, CE_R_LOAD, idx)) {
            s->expired = false; /* writing LOAD re-arms a one-shot */
        }
        ce_timer_sync(s, role_in(s, CE_R_LOAD, idx) ||
                         role_in(s, CE_R_PRESCALE, idx));
        break;
    case CE_GPIO: {
        uint32_t nv = fget(s, CE_R_OUT);
        /* clear first: when one write both sets and clears a pin, set wins
         * (STM32 BSRR and most set/reset register pairs behave this way) */
        if (role_in(s, CE_R_CLR, idx)) {
            nv &= ~wval(s, CE_R_CLR, idx, val);
        }
        if (role_in(s, CE_R_SET, idx)) {
            nv |= wval(s, CE_R_SET, idx, val);
        }
        fset(s, CE_R_OUT, nv);
        ce_gpio_publish(s, fget(s, CE_R_OUT));
        break;
    }
    case CE_I2C:
        ce_i2c_write(s, idx, val, bm);
        break;
    case CE_SPI:
        ce_spi_write(s, idx, old, val, bm);
        break;
    case CE_MMC:
        ce_mmc_write(s, idx, val, bm);
        break;
    default:
        break;
    }
    /* trigger bits never stick */
    s->regs[idx] &= ~r->trigger;
    ce_update_irq(s);
}

/* clock gate: false while the gating bit in another block is 0 */
static bool ce_clock_on(CEPeriphState *s)
{
    CEPeriphState *g;

    if (!s->d->gate_periph || !ce_all) {
        return true;
    }
    g = g_hash_table_lookup(ce_all, s->d->gate_periph);
    if (!g) {
        return true;
    }
    ce_refresh(g);
    if (bget(g, &s->d->gate)) {
        return true;
    }
    if (!s->gate_warned) {
        s->gate_warned = true;
        warn_report("eac: %s accessed while its clock is off (%s gate bit is 0): "
                    "reads return 0, writes are dropped", s->d->name, s->d->gate_periph);
    }
    return false;
}

static uint64_t ce_read(void *opaque, hwaddr off, unsigned size)
{
    CEPeriphState *s = opaque;
    bool on = ce_clock_on(s);
    uint64_t v = on ? ce_read_inner(s, off, size) : 0;

    if (!on && tracing()) {
        fprintf(stderr, "[eac] %s R +0x%03" HWADDR_PRIx " = 0 (clock off)\n",
                s->d->name, off);
    }
    ce_rec("\"t\":\"r\",\"p\":\"%s\",\"o\":%u,\"n\":%u,\"v\":%u%s",
           s->d->name, (unsigned)off, size, (uint32_t)v, on ? "" : ",\"g\":1");
    return v;
}

static void ce_write(void *opaque, hwaddr off, uint64_t val64, unsigned size)
{
    CEPeriphState *s = opaque;
    bool on = ce_clock_on(s);

    ce_rec("\"t\":\"w\",\"p\":\"%s\",\"o\":%u,\"n\":%u,\"v\":%u%s",
           s->d->name, (unsigned)off, size, (uint32_t)val64, on ? "" : ",\"g\":1");
    if (!on) {
        if (tracing()) {
            fprintf(stderr, "[eac] %s W +0x%03" HWADDR_PRIx " <- 0x%08x dropped "
                    "(clock off)\n", s->d->name, off, (uint32_t)val64);
        }
        return;
    }
    ce_write_inner(s, off, val64, size);
}

static const MemoryRegionOps ce_ops = {
    .read = ce_read,
    .write = ce_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid.min_access_size = 1,
    .valid.max_access_size = 4,
    .impl.min_access_size = 1,
    .impl.max_access_size = 4,
};

/* ---- QOM plumbing ---------------------------------------------------- */

static void ce_reset(DeviceState *dev)
{
    CEPeriphState *s = EAC_PERIPH(dev);

    for (int i = 0; i < s->d->nregs; i++) {
        if (!(s->por_done && (s->d->regs[i].flags & CE_KEEP))) {
            s->regs[i] = s->d->regs[i].reset;
        }
    }
    if (s->cause_pending) {
        s->regs[s->d->reset_cause.reg1 - 1] |= s->d->reset_cause.mask;
        s->cause_pending = false;
    }
    s->por_done = true;
    s->rx_head = s->rx_count = 0;
    if (s->timer) {
        ptimer_transaction_begin(s->timer);
        ptimer_stop(s->timer);
        ptimer_transaction_commit(s->timer);
    }
    s->running = false;
    s->expired = false;
    s->tfreq = 0;
    s->gpio_out = fget(s, CE_R_OUT);
    if (s->mmc_rx) {
        g_byte_array_set_size(s->mmc_rx, 0);
        g_byte_array_set_size(s->mmc_tx, 0);
    }
    s->mmc_rx_pos = 0;
    s->mmc_tx_expect = 0;
    s->ns_ier = s->ns_mcr = s->ns_scr = s->ns_dll = s->ns_dlm = s->ns_fcr = 0;
    s->ns_lcr = 0x03;
    s->ns_thre_pend = false;
    for (int i = 0; i < MAX(s->d->nirqs, 1); i++) {
        s->lvl[i] = false;
        qemu_set_irq(s->lines[i], 0);
    }
    s->host_irq = 0;
}

static void ce_realize(DeviceState *dev, Error **errp)
{
    CEPeriphState *s = EAC_PERIPH(dev);

    if (!s->d) {
        error_setg(errp, "eac-periph: no descriptor");
        return;
    }
    s->regs = g_new0(uint32_t, MAX(s->d->nregs, 1));
    memory_region_init_io(&s->iomem, OBJECT(s), &ce_ops, s, s->d->name,
                          s->d->size);
    sysbus_init_mmio(SYS_BUS_DEVICE(s), &s->iomem);
    for (int i = 0; i < MIN(MAX(s->d->nirqs, 1), CE_MAX_IRQS); i++) {
        sysbus_init_irq(SYS_BUS_DEVICE(s), &s->lines[i]);
    }

    if (!ce_all) {
        ce_all = g_hash_table_new(g_str_hash, g_str_equal);
    }
    g_hash_table_insert(ce_all, (gpointer)s->d->name, s);

    switch (s->d->model) {
    case CE_UART:
    case CE_NS16550:
        qemu_chr_fe_set_handlers(&s->chr, ce_uart_can_rx, ce_uart_rx, NULL,
                                 NULL, s, NULL, true);
        break;
    case CE_TIMER:
        s->timer = ptimer_init(ce_timer_tick, s,
                               PTIMER_POLICY_WRAP_AFTER_ONE_PERIOD |
                               PTIMER_POLICY_CONTINUOUS_TRIGGER |
                               PTIMER_POLICY_NO_IMMEDIATE_TRIGGER |
                               PTIMER_POLICY_NO_IMMEDIATE_RELOAD |
                               PTIMER_POLICY_NO_COUNTER_ROUND_DOWN);
        ptimer_transaction_begin(s->timer);
        ptimer_set_freq(s->timer, s->d->clock_hz ? s->d->clock_hz : 1000000);
        ptimer_transaction_commit(s->timer);
        break;
    case CE_MMC:
        s->mmc_rx = g_byte_array_new();
        s->mmc_tx = g_byte_array_new();
        break;
    case CE_HOST:
        if (!ce_hosts) {
            ce_hosts = g_hash_table_new(g_str_hash, g_str_equal);
        }
        g_hash_table_insert(ce_hosts, (gpointer)s->d->name, s);
        break;
    default:
        break;
    }
}

static Property ce_props[] = {
    DEFINE_PROP_CHR("chardev", CEPeriphState, chr),
    DEFINE_PROP_END_OF_LIST(),
};

static void ce_class_init(ObjectClass *klass, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);

    dc->realize = ce_realize;
    dc->reset = ce_reset;
    dc->user_creatable = false;
    device_class_set_props(dc, ce_props);
}

static const TypeInfo ce_info = {
    .name = TYPE_EAC_PERIPH,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(CEPeriphState),
    .class_init = ce_class_init,
};

static void ce_register_types(void)
{
    type_register_static(&ce_info);
}
type_init(ce_register_types)

DeviceState *eac_periph_create(const CEPeriphDesc *desc, hwaddr base,
                                   qemu_irq *irqs, int nirqs)
{
    DeviceState *dev = qdev_new(TYPE_EAC_PERIPH);
    CEPeriphState *s = EAC_PERIPH(dev);

    s->d = desc;
    if (desc->model == CE_UART || desc->model == CE_NS16550) {
        qdev_prop_set_chr(dev, "chardev", serial_hd(desc->uart_index));
    }
    sysbus_realize_and_unref(SYS_BUS_DEVICE(dev), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(dev), 0, base);
    for (int i = 0; i < nirqs && i < MAX(desc->nirqs, 1); i++) {
        if (irqs[i]) {
            sysbus_connect_irq(SYS_BUS_DEVICE(dev), i, irqs[i]);
        }
    }
    return dev;
}
