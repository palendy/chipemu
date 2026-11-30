/*
 * chipemu runtime for QEMU: one table-driven device that implements the
 * behaviour templates (generic / uart / timer / gpio / i2c / spi / mmc).
 *
 * Each peripheral is described by a CEPeriphDesc: a register table plus
 * "role bindings" that say which register field plays which part
 * (e.g. role TX_DATA = UART0.DR[7:0]). The generator fills these tables
 * from chip.yaml.
 *
 * Set CHIPEMU_TRACE=1 in the environment to log every register access.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#include "qemu/osdep.h"
#include "qemu/log.h"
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
#include "chipemu.h"

#define CE_RXFIFO 16

struct CEPeriphState {
    SysBusDevice parent_obj;

    MemoryRegion iomem;
    qemu_irq irq;
    CharBackend chr;

    const CEPeriphDesc *d;
    uint32_t *regs;

    /* uart */
    uint8_t rxfifo[CE_RXFIFO];
    int rx_head;
    int rx_count;

    /* timer */
    ptimer_state *timer;
    bool running;

    /* gpio */
    uint32_t gpio_out;

    /* mmc */
    GByteArray *mmc_rx;
    guint mmc_rx_pos;
    GByteArray *mmc_tx;
    uint32_t mmc_tx_expect;
};

static int ce_trace = -1;

static bool tracing(void)
{
    if (ce_trace < 0) {
        const char *e = getenv("CHIPEMU_TRACE");
        ce_trace = e && *e && strcmp(e, "0") != 0;
    }
    return ce_trace;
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

static uint32_t fget(CEPeriphState *s, CERole r)
{
    uint32_t m;
    if (!bound(s, r)) {
        return 0;
    }
    m = s->d->bind[r].mask;
    return (s->regs[breg(s, r)] & m) >> ctz32(m);
}

static void fset(CEPeriphState *s, CERole r, uint32_t v)
{
    uint32_t m;
    int i;
    if (!bound(s, r)) {
        return;
    }
    m = s->d->bind[r].mask;
    i = breg(s, r);
    s->regs[i] = (s->regs[i] & ~m) | ((v << ctz32(m)) & m);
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
    return (val & m) >> ctz32(m);
}

/* trigger bit(s) of role r written as 1 in this access */
static bool role_hit(CEPeriphState *s, CERole r, int idx, uint32_t val,
                     uint32_t bm)
{
    return role_in(s, r, idx) && (val & bm & s->d->bind[r].mask);
}

static int find_reg(CEPeriphState *s, hwaddr off)
{
    for (int i = 0; i < s->d->nregs; i++) {
        if (s->d->regs[i].offset == off) {
            return i;
        }
    }
    return -1;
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

static void ce_update_irq(CEPeriphState *s)
{
    bool lvl = false;
    bool en = bound(s, CE_R_IRQ_EN) ? fget(s, CE_R_IRQ_EN) != 0 : false;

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
    qemu_set_irq(s->irq, lvl);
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
    }
    ce_update_irq(s);
}

static void ce_timer_sync(CEPeriphState *s, bool load_written)
{
    bool en = bound(s, CE_R_ENABLE) ? fget(s, CE_R_ENABLE) != 0 : true;
    uint32_t load = fget(s, CE_R_LOAD);

    ptimer_transaction_begin(s->timer);
    if (load_written) {
        ptimer_set_limit(s->timer, load, 1);
    }
    if (en && !s->running && load) {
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
        fprintf(stderr, "[chipemu] %s OUT 0x%08x -> 0x%08x\n", s->d->name,
                s->gpio_out, nv);
    }
    s->gpio_out = nv;
    if (chipemu_bridge_present()) {
        QDict *r = chipemu_bridge_call(s->d->name, "\"op\":\"out\","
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

    if (role_hit(s, CE_R_START, idx, val, bm)) {
        uint32_t addr = wval(s, CE_R_ADDR, idx, val);
        bool rd = wval(s, CE_R_READ_DIR, idx, val) != 0;
        r = chipemu_bridge_call(s->d->name, "\"op\":\"start\",\"addr\":%u,"
                                "\"read\":%s", addr, rd ? "true" : "false");
        fset(s, CE_R_NACK, !ce_bridge_ack(r));
        qobject_unref(r);
        any = true;
    }
    if (role_hit(s, CE_R_WRITE, idx, val, bm)) {
        uint32_t b = wval(s, CE_R_TX_DATA, idx, val) & 0xff;
        r = chipemu_bridge_call(s->d->name, "\"op\":\"write\",\"data\":%u", b);
        fset(s, CE_R_NACK, !ce_bridge_ack(r));
        qobject_unref(r);
        any = true;
    }
    if (role_hit(s, CE_R_READ, idx, val, bm)) {
        r = chipemu_bridge_call(s->d->name, "\"op\":\"read\"");
        fset(s, CE_R_RX_DATA, r ? qdict_get_try_int(r, "data", 0xff) : 0xff);
        qobject_unref(r);
        any = true;
    }
    if (role_hit(s, CE_R_STOP, idx, val, bm)) {
        r = chipemu_bridge_call(s->d->name, "\"op\":\"stop\"");
        qobject_unref(r);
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
            r = chipemu_bridge_call(s->d->name, "\"op\":\"cs\",\"value\":%u",
                                    fget(s, CE_R_CS));
            qobject_unref(r);
        }
    }
    if (role_in(s, CE_R_TX_DATA, idx) &&
        (bm & s->d->bind[CE_R_TX_DATA].mask)) {
        uint32_t tx = wval(s, CE_R_TX_DATA, idx, val);
        uint32_t rx = 0xff;
        r = chipemu_bridge_call(s->d->name, "\"op\":\"xfer\",\"data\":%u", tx);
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
        QDict *r = chipemu_bridge_call(s->d->name, "\"op\":\"cmd\","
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
            QDict *r = chipemu_bridge_call(s->d->name, "\"op\":\"write_data\","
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

static uint64_t ce_read(void *opaque, hwaddr off, unsigned size)
{
    CEPeriphState *s = opaque;
    hwaddr aligned = off & ~3ULL;
    int idx = find_reg(s, aligned);
    uint32_t v;

    if (idx < 0) {
        qemu_log_mask(LOG_UNIMP, "chipemu %s: read of unmodelled offset "
                      "0x%" HWADDR_PRIx "\n", s->d->name, off);
        if (tracing()) {
            fprintf(stderr, "[chipemu] %s R +0x%03" HWADDR_PRIx " ?? (unmodelled)\n",
                    s->d->name, off);
        }
        return 0;
    }

    /* live status overlays */
    if (role_in(s, CE_R_TX_READY, idx)) {
        fset(s, CE_R_TX_READY, ~0u);
    }
    if (role_in(s, CE_R_BUSY, idx)) {
        fset(s, CE_R_BUSY, 0);
    }
    switch (s->d->model) {
    case CE_UART:
        if (role_in(s, CE_R_RX_VALID, idx)) {
            fset(s, CE_R_RX_VALID, s->rx_count > 0);
        }
        break;
    case CE_TIMER:
        if (role_in(s, CE_R_COUNT, idx)) {
            fset(s, CE_R_COUNT, ce_timer_count(s));
        }
        break;
    case CE_GPIO:
        if (role_in(s, CE_R_IN, idx) && chipemu_bridge_present()) {
            QDict *r = chipemu_bridge_call(s->d->name, "\"op\":\"read_in\"");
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
        fprintf(stderr, "[chipemu] %s R %-10s = 0x%08x\n", s->d->name,
                s->d->regs[idx].name, v);
    }
    v >>= (off & 3) * 8;
    return size == 4 ? v : (v & ((1u << (size * 8)) - 1));
}

static void ce_write(void *opaque, hwaddr off, uint64_t val64, unsigned size)
{
    CEPeriphState *s = opaque;
    hwaddr aligned = off & ~3ULL;
    int idx = find_reg(s, aligned);
    unsigned shift = (off & 3) * 8;
    uint32_t bm = (size == 4 ? 0xffffffffu : ((1u << (size * 8)) - 1)) << shift;
    uint32_t val = (uint32_t)val64 << shift;
    const CEReg *r;
    uint32_t old, wm;

    if (idx < 0) {
        qemu_log_mask(LOG_UNIMP, "chipemu %s: write of unmodelled offset "
                      "0x%" HWADDR_PRIx "\n", s->d->name, off);
        if (tracing()) {
            fprintf(stderr, "[chipemu] %s W +0x%03" HWADDR_PRIx " ?? <- 0x%08x"
                    " (unmodelled)\n", s->d->name, off, (uint32_t)val64);
        }
        return;
    }
    r = &s->d->regs[idx];
    if (tracing()) {
        fprintf(stderr, "[chipemu] %s W %-10s <- 0x%08x\n", s->d->name,
                r->name, val);
    }
    if (r->flags & CE_ACC_RO) {
        return;
    }

    old = s->regs[idx];
    wm = r->wmask & bm;
    s->regs[idx] = (old & ~wm) | (val & wm);
    s->regs[idx] &= ~(val & r->w1c & bm);

    switch (s->d->model) {
    case CE_UART:
        if (role_in(s, CE_R_TX_DATA, idx) &&
            (bm & s->d->bind[CE_R_TX_DATA].mask)) {
            uint8_t c = wval(s, CE_R_TX_DATA, idx, val);
            qemu_chr_fe_write_all(&s->chr, &c, 1);
        }
        break;
    case CE_TIMER:
        ce_timer_sync(s, role_in(s, CE_R_LOAD, idx));
        break;
    case CE_GPIO: {
        uint32_t nv = fget(s, CE_R_OUT);
        if (role_in(s, CE_R_SET, idx)) {
            nv |= wval(s, CE_R_SET, idx, val);
        }
        if (role_in(s, CE_R_CLR, idx)) {
            nv &= ~wval(s, CE_R_CLR, idx, val);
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
    CEPeriphState *s = CHIPEMU_PERIPH(dev);

    for (int i = 0; i < s->d->nregs; i++) {
        s->regs[i] = s->d->regs[i].reset;
    }
    s->rx_head = s->rx_count = 0;
    if (s->timer) {
        ptimer_transaction_begin(s->timer);
        ptimer_stop(s->timer);
        ptimer_transaction_commit(s->timer);
    }
    s->running = false;
    s->gpio_out = fget(s, CE_R_OUT);
    if (s->mmc_rx) {
        g_byte_array_set_size(s->mmc_rx, 0);
        g_byte_array_set_size(s->mmc_tx, 0);
    }
    s->mmc_rx_pos = 0;
    s->mmc_tx_expect = 0;
    qemu_set_irq(s->irq, 0);
}

static void ce_realize(DeviceState *dev, Error **errp)
{
    CEPeriphState *s = CHIPEMU_PERIPH(dev);

    if (!s->d) {
        error_setg(errp, "chipemu-periph: no descriptor");
        return;
    }
    s->regs = g_new0(uint32_t, MAX(s->d->nregs, 1));
    memory_region_init_io(&s->iomem, OBJECT(s), &ce_ops, s, s->d->name,
                          s->d->size);
    sysbus_init_mmio(SYS_BUS_DEVICE(s), &s->iomem);
    sysbus_init_irq(SYS_BUS_DEVICE(s), &s->irq);

    switch (s->d->model) {
    case CE_UART:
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
    .name = TYPE_CHIPEMU_PERIPH,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(CEPeriphState),
    .class_init = ce_class_init,
};

static void ce_register_types(void)
{
    type_register_static(&ce_info);
}
type_init(ce_register_types)

DeviceState *chipemu_periph_create(const CEPeriphDesc *desc, hwaddr base,
                                   qemu_irq irq)
{
    DeviceState *dev = qdev_new(TYPE_CHIPEMU_PERIPH);
    CEPeriphState *s = CHIPEMU_PERIPH(dev);

    s->d = desc;
    if (desc->model == CE_UART) {
        qdev_prop_set_chr(dev, "chardev", serial_hd(desc->uart_index));
    }
    sysbus_realize_and_unref(SYS_BUS_DEVICE(dev), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(dev), 0, base);
    if (irq) {
        sysbus_connect_irq(SYS_BUS_DEVICE(dev), 0, irq);
    }
    return dev;
}
