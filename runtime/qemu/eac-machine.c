/*
 * eac generic machine: builds a Cortex-M or Cortex-A SoC at runtime
 * from a chip description produced by `eac gen` (chip.emu.json).
 *
 *   qemu-system-aarch64 -M eac,spec=build/demo_m4/chip.emu.json ...
 *
 * QEMU is built once; new chips need only a new spec file.
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#include "qemu/osdep.h"
#include "qemu/error-report.h"
#include "qapi/error.h"
#include "qapi/qmp/qdict.h"
#include "qapi/qmp/qjson.h"
#include "qapi/qmp/qlist.h"
#include "qapi/qmp/qnum.h"
#include "qapi/qmp/qobject.h"
#include "qapi/qmp/qstring.h"
#include "hw/boards.h"
#include "hw/arm/boot.h"
#include "hw/arm/armv7m.h"
#include "hw/char/pl011.h"
#include "hw/intc/arm_gic.h"
#include "hw/qdev-clock.h"
#include "hw/qdev-properties.h"
#include "hw/sysbus.h"
#include "hw/loader.h"
#include "exec/address-spaces.h"
#include "sysemu/sysemu.h"
#include "target/arm/cpu.h"
#include "chardev/char.h"
#include "chardev/char-fe.h"
#include "eac.h"

const char *const eac_role_names[CE_R__COUNT] = {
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

#define TYPE_EAC_MACHINE MACHINE_TYPE_NAME("eac")
OBJECT_DECLARE_SIMPLE_TYPE(EacMachineState, EAC_MACHINE)

struct EacMachineState {
    MachineState parent;
    char *spec;
    char *flash;
    struct arm_boot_info binfo;
};

/* ---- JSON helpers ---------------------------------------------------- */

static uint64_t ju(QDict *d, const char *key, uint64_t def)
{
    QNum *n = d ? qobject_to(QNum, qdict_get(d, key)) : NULL;
    uint64_t u;
    int64_t i;
    if (!n) {
        return def;
    }
    if (qnum_get_try_uint(n, &u)) {
        return u;
    }
    if (qnum_get_try_int(n, &i)) {
        return i;
    }
    return def;
}

static const char *js(QDict *d, const char *key, const char *def)
{
    const char *s = d ? qdict_get_try_str(d, key) : NULL;
    return s ? s : def;
}

static bool jb(QDict *d, const char *key, bool def)
{
    return d ? qdict_get_try_bool(d, key, def) : def;
}

static CEModel model_from_str(const char *m)
{
    static const struct { const char *n; CEModel m; } t[] = {
        { "generic", CE_GENERIC }, { "uart", CE_UART }, { "timer", CE_TIMER },
        { "gpio", CE_GPIO }, { "i2c", CE_I2C }, { "spi", CE_SPI },
        { "mmc", CE_MMC }, { "host", CE_HOST }, { "ns16550", CE_NS16550 },
    };
    for (size_t i = 0; i < ARRAY_SIZE(t); i++) {
        if (!strcmp(t[i].n, m)) {
            return t[i].m;
        }
    }
    error_report("eac: unknown peripheral model '%s'", m);
    exit(1);
}

/* JSON number list -> v[], returns the list length */
static int num_list(QList *q, uint64_t *v, int max)
{
    int i = 0;
    QListEntry *e;

    QLIST_FOREACH_ENTRY(q, e) {
        QNum *n = qobject_to(QNum, qlist_entry_obj(e));
        int64_t sv;
        if (i < max && n && !qnum_get_try_uint(n, &v[i]) &&
            qnum_get_try_int(n, &sv)) {
            v[i] = sv;
        }
        i++;
    }
    return i;
}

/* [reg1, mask, reg1, mask] -> two bindings */
static void bind_pair(QList *q, CEBind *a, CEBind *b)
{
    uint64_t v[4] = { 0 };
    num_list(q, v, 4);
    a->reg1 = v[0];
    a->mask = v[1];
    b->reg1 = v[2];
    b->mask = v[3];
}

static CEPeriphDesc *desc_from_json(QDict *p)
{
    CEPeriphDesc *d = g_new0(CEPeriphDesc, 1);
    QList *regs = qdict_haskey(p, "regs") ? qdict_get_qlist(p, "regs") : NULL;
    QDict *bind = qdict_haskey(p, "bind") ? qdict_get_qdict(p, "bind") : NULL;
    CEReg *rt;
    QListEntry *e;
    int i = 0;

    d->name = g_strdup(js(p, "name", "?"));
    d->model = model_from_str(js(p, "model", "generic"));
    d->size = ju(p, "size", 0x1000);
    d->clock_hz = ju(p, "clock_hz", 1000000);
    d->count_up = jb(p, "count_up", false);
    d->periodic_default = jb(p, "periodic_default", true);
    d->uart_index = ju(p, "uart_index", 0);
    d->nirqs = qdict_haskey(p, "irqs") ? qlist_size(qdict_get_qlist(p, "irqs"))
                                       : 1;
    if (d->nirqs > CE_MAX_IRQS) {
        error_report("eac: %s has %d interrupt lines (max %d)", d->name,
                     d->nirqs, CE_MAX_IRQS);
        exit(1);
    }
    if (qdict_haskey(p, "mirrors")) {
        QList *l = qdict_get_qlist(p, "mirrors");
        CEMirror *m = g_new0(CEMirror, MAX(qlist_size(l), 1));
        QLIST_FOREACH_ENTRY(l, e) {
            uint64_t v[6] = { 0 };
            int n = num_list(qobject_to(QList, qlist_entry_obj(e)), v, 6);
            CEMirror *mm = &m[d->nmirrors++];
            mm->dst.reg1 = v[0]; mm->dst.mask = v[1];
            mm->src.reg1 = v[2]; mm->src.mask = v[3];
            if (n >= 6) {
                mm->and_en.reg1 = v[4]; mm->and_en.mask = v[5];
            }
        }
        d->mirrors = m;
    }
    if (qdict_haskey(p, "irq_sources")) {
        QList *l = qdict_get_qlist(p, "irq_sources");
        CEIrqSrc *m = g_new0(CEIrqSrc, MAX(qlist_size(l), 1));
        QLIST_FOREACH_ENTRY(l, e) {
            bind_pair(qobject_to(QList, qlist_entry_obj(e)), &m[d->nirqsrc].flag,
                      &m[d->nirqsrc].en);
            d->nirqsrc++;
        }
        d->irqsrc = m;
    }

    if (qdict_haskey(p, "clears")) {
        QList *l = qdict_get_qlist(p, "clears");
        CEClear *c = g_new0(CEClear, MAX(qlist_size(l), 1));
        QLIST_FOREACH_ENTRY(l, e) {
            uint64_t v[5] = { 0 };
            num_list(qobject_to(QList, qlist_entry_obj(e)), v, 5);
            CEClear *cc = &c[d->nclears++];
            cc->src.reg1 = v[0]; cc->src.mask = v[1];
            cc->dst.reg1 = v[2]; cc->dst.mask = v[3];
            cc->any_write = v[4] != 0;
        }
        d->clears = c;
    }
    if (qdict_haskey(p, "gate")) {
        QDict *g = qdict_get_qdict(p, "gate");
        d->gate_periph = g_strdup(js(g, "p", ""));
        d->gate.reg1 = ju(g, "reg1", 0);
        d->gate.mask = ju(g, "mask", 0);
    }
    d->oneshot_clears_enable = jb(p, "oneshot_clears_enable", false);
    d->address_in_tx = jb(p, "address_in_tx", false);
    d->stop_clears_nack = jb(p, "stop_clears_nack", false);
    d->read_sets_nack = jb(p, "read_sets_nack", false);
    d->reg_shift = ju(p, "reg_shift", 0);
    if (qdict_haskey(p, "sysreset")) {
        uint64_t v[3] = { 0 };
        int n = num_list(qdict_get_qlist(p, "sysreset"), v, 3);
        d->sysreset.reg1 = v[0];
        d->sysreset.mask = v[1];
        d->sysreset_keyed = n >= 3;
        d->sysreset_key = v[2];
    }
    if (qdict_haskey(p, "reset_cause")) {
        uint64_t v[2] = { 0 };
        num_list(qdict_get_qlist(p, "reset_cause"), v, 2);
        d->reset_cause.reg1 = v[0];
        d->reset_cause.mask = v[1];
    }

    d->nregs = regs ? qlist_size(regs) : 0;
    rt = g_new0(CEReg, MAX(d->nregs, 1));
    if (regs) {
        QLIST_FOREACH_ENTRY(regs, e) {
            QDict *r = qobject_to(QDict, qlist_entry_obj(e));
            rt[i].name = g_strdup(js(r, "name", "?"));
            rt[i].offset = ju(r, "offset", 0);
            rt[i].reset = ju(r, "reset", 0);
            rt[i].wmask = ju(r, "wmask", 0xffffffff);
            rt[i].w1c = ju(r, "w1c", 0);
            rt[i].w0c = ju(r, "w0c", 0);
            rt[i].trigger = ju(r, "trigger", 0);
            rt[i].flags = ju(r, "flags", 0);
            if (qdict_haskey(r, "bank")) {
                uint64_t v[3] = { 0 };
                num_list(qdict_get_qlist(r, "bank"), v, 3);
                rt[i].bank_reg1 = v[0];
                rt[i].bank_mask = v[1];
                rt[i].bank_want = v[2] != 0;
            }
            i++;
        }
    }
    d->regs = rt;

    for (int r = 0; r < CE_R__COUNT && bind; r++) {
        QList *b = qdict_haskey(bind, eac_role_names[r])
                       ? qdict_get_qlist(bind, eac_role_names[r]) : NULL;
        if (b && (qlist_size(b) == 2 || qlist_size(b) == 3)) {
            QNum *n0 = qobject_to(QNum, qlist_peek(b));
            QListEntry *second = QTAILQ_NEXT(QTAILQ_FIRST(&b->head), next);
            QNum *n1 = qobject_to(QNum, second->value);
            int64_t reg1 = 0;
            uint64_t mask = 0;
            qnum_get_try_int(n0, &reg1);
            if (!qnum_get_try_uint(n1, &mask)) {
                int64_t m;
                qnum_get_try_int(n1, &m);
                mask = m;
            }
            d->bind[r].reg1 = reg1;
            d->bind[r].mask = mask;
            d->bind[r].inv = qlist_size(b) == 3;
        }
    }
    return d;
}

/* ---- machine init ---------------------------------------------------- */

/* memory kind "raz": an address window where the bus answers without a device:
 * reads return 0, writes are ignored, no bus error (e.g. an interconnect's default
 * slave). Mapped below everything else, so memories and peripherals inside win. */
static uint64_t raz_read(void *opaque, hwaddr addr, unsigned size)
{
    return 0;
}

static void raz_write(void *opaque, hwaddr addr, uint64_t val, unsigned size)
{
}

static const MemoryRegionOps raz_ops = {
    .read = raz_read,
    .write = raz_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 1, .max_access_size = 8 },
    .impl = { .min_access_size = 1, .max_access_size = 8 },
};

static void add_memory(MemoryRegion *sysmem, QDict *chip, const char *chip_name,
                       EacMachineState *cms)
{
    QList *mem = qdict_get_qlist(chip, "memory");
    QListEntry *e;
    uint64_t best_ram = 0;

    GHashTable *byname = g_hash_table_new(g_str_hash, g_str_equal);

    QLIST_FOREACH_ENTRY(mem, e) {
        QDict *m = qobject_to(QDict, qlist_entry_obj(e));
        MemoryRegion *mr = g_new(MemoryRegion, 1);
        g_autofree char *nm = g_strdup_printf("%s.%s", chip_name,
                                              js(m, "name", "mem"));
        const char *kind = js(m, "kind", "ram");
        uint64_t base = ju(m, "base", 0), size = ju(m, "size", 0);

        if (!strcmp(kind, "alias")) {
            /* a second address for an earlier region (e.g. flash at 0x0) */
            MemoryRegion *target = g_hash_table_lookup(byname,
                                                       js(m, "of", ""));
            if (!target) {
                error_report("eac: alias %s: region '%s' must be listed "
                             "before it", nm, js(m, "of", ""));
                exit(1);
            }
            memory_region_init_alias(mr, NULL, nm, target, 0, size);
            memory_region_add_subregion(sysmem, base, mr);
            continue;
        }
        if (!strcmp(kind, "raz")) {
            memory_region_init_io(mr, NULL, &raz_ops, NULL, nm, size);
            memory_region_add_subregion_overlap(sysmem, base, mr, -1000);
            continue;
        }
        g_hash_table_insert(byname, (gpointer)js(m, "name", "mem"), mr);
        if (!strcmp(kind, "ram")) {
            memory_region_init_ram(mr, NULL, nm, size, &error_fatal);
            if (size > best_ram) {
                best_ram = size;
                cms->binfo.loader_start = base;
                cms->binfo.ram_size = size;
            }
        } else {
            /* flash / rom: read-only to the CPU, written by the loader */
            memory_region_init_rom(mr, NULL, nm, size, &error_fatal);
        }
        memory_region_add_subregion(sysmem, base, mr);

        /* "download": the flash image goes into the boot flash region */
        if (cms->flash && strcmp(kind, "ram") &&
            base <= ju(qdict_get_qdict(chip, "cpu"), "reset_vector", 0) &&
            ju(qdict_get_qdict(chip, "cpu"), "reset_vector", 0) < base + size) {
            if (load_image_targphys(cms->flash, base, size) < 0) {
                error_report("eac: cannot load flash image %s into %s "
                             "(%" PRIu64 " bytes)", cms->flash, nm, size);
                exit(1);
            }
        }
    }
    g_hash_table_destroy(byname);
}

typedef qemu_irq (*IrqLookup)(void *opaque, int irq);

static void add_peripherals(QDict *chip, IrqLookup lookup, void *opaque)
{
    QList *pl = qdict_get_qlist(chip, "peripherals");
    QListEntry *e;

    QLIST_FOREACH_ENTRY(pl, e) {
        QDict *p = qobject_to(QDict, qlist_entry_obj(e));
        const char *model = js(p, "model", "generic");
        uint64_t base = ju(p, "base", 0);
        qemu_irq irqs[CE_MAX_IRQS] = { NULL };
        int n = 0;

        if (qdict_haskey(p, "irqs")) {
            QListEntry *ie;
            QLIST_FOREACH_ENTRY(qdict_get_qlist(p, "irqs"), ie) {
                QNum *q = qobject_to(QNum, qlist_entry_obj(ie));
                int64_t v = -1;
                if (q) {
                    qnum_get_try_int(q, &v);
                }
                if (n < CE_MAX_IRQS) {
                    irqs[n++] = v >= 0 ? lookup(opaque, v) : NULL;
                }
            }
        } else if (qdict_haskey(p, "irq")) {
            irqs[n++] = lookup(opaque, ju(p, "irq", 0));
        }

        if (!strcmp(model, "pl011")) {
            pl011_create(base, irqs[0], serial_hd(ju(p, "uart_index", 0)));
            continue;
        }
        eac_periph_create(desc_from_json(p), base, irqs, n);
    }
}

static qemu_irq nvic_lookup(void *opaque, int irq)
{
    return qdev_get_gpio_in(DEVICE(opaque), irq);
}

static qemu_irq gic_lookup(void *opaque, int intid)
{
    if (intid < 32) {
        error_report("eac: peripheral IRQ %d is not an SPI (must be >= 32)",
                     intid);
        exit(1);
    }
    return qdev_get_gpio_in(DEVICE(opaque), intid - 32);
}

static void init_m(EacMachineState *cms, QDict *chip, QDict *cpu)
{
    MachineState *ms = MACHINE(cms);
    MemoryRegion *sysmem = get_system_memory();
    uint64_t hz = ju(cpu, "clock_hz", 50000000);
    Clock *sysclk = clock_new(OBJECT(ms), "SYSCLK");
    Clock *refclk = clock_new(OBJECT(ms), "REFCLK");
    g_autofree char *cpu_type = g_strdup_printf("%s-" TYPE_ARM_CPU,
                                                js(cpu, "core", "cortex-m4"));
    DeviceState *armv7m;
    QList *mem;
    QListEntry *e;
    uint64_t boot_base = 0, boot_size = 0;

    clock_set_hz(sysclk, hz);
    clock_set_hz(refclk, hz / 8);

    armv7m = qdev_new(TYPE_ARMV7M);
    object_property_add_child(OBJECT(ms), "armv7m", OBJECT(armv7m));
    qdev_prop_set_uint32(armv7m, "num-irq", ju(cpu, "nvic_irqs", 64));
    qdev_prop_set_string(armv7m, "cpu-type", cpu_type);
    /* Cortex-M3/M4 bit-band aliases (0x22000000 -> SRAM, 0x42000000 -> periph):
     * optional per vendor; STM32 implements it, ST's HAL relies on it. */
    qdev_prop_set_bit(armv7m, "enable-bitband", jb(cpu, "bitband", false));
    qdev_connect_clock_in(armv7m, "cpuclk", sysclk);
    qdev_connect_clock_in(armv7m, "refclk", refclk);
    object_property_set_link(OBJECT(armv7m), "memory", OBJECT(sysmem),
                             &error_abort);
    if (qdict_haskey(cpu, "mpu_regions")) {
        /* cpu.mpu_regions: 0 = no MPU (MPU_TYPE reads 0), else 8 or 16 regions */
        qdev_prop_set_uint32(armv7m, "mpu-ns-regions", ju(cpu, "mpu_regions", 8));
        qdev_prop_set_uint32(armv7m, "mpu-s-regions", ju(cpu, "mpu_regions", 8));
    }
    sysbus_realize_and_unref(SYS_BUS_DEVICE(armv7m), &error_fatal);
    if (qdict_haskey(cpu, "nvic_prio_bits")) {
        /* cpu.nvic_prio_bits: implemented priority bits (NVIC_IPR/SHPR keep only the
         * top N bits). QEMU 8.2 has no property for it; the NVIC reads it at use. */
        ARMV7M(armv7m)->nvic.num_prio_bits = ju(cpu, "nvic_prio_bits", 8);
    }

    add_peripherals(chip, nvic_lookup, armv7m);

    /* raw images given with -kernel go to the boot (vector table) region */
    mem = qdict_get_qlist(chip, "memory");
    QLIST_FOREACH_ENTRY(mem, e) {
        QDict *m = qobject_to(QDict, qlist_entry_obj(e));
        if (ju(m, "base", 1) == ju(cpu, "reset_vector", 0)) {
            boot_base = ju(m, "base", 0);
            boot_size = ju(m, "size", 0);
        }
    }
    armv7m_load_kernel(ARM_CPU(first_cpu), ms->kernel_filename, boot_base,
                       boot_size);
}

static void init_a(EacMachineState *cms, QDict *chip, QDict *cpu)
{
    MachineState *ms = MACHINE(cms);
    MemoryRegion *sysmem = get_system_memory();
    QDict *gic = qdict_get_qdict(cpu, "gic");
    int ncpu = ju(cpu, "count", 1);
    int nspi = ju(gic, "num_spi", 64);
    g_autofree char *cpu_type = g_strdup_printf("%s-" TYPE_ARM_CPU,
                                                js(cpu, "core", "cortex-a53"));
    DeviceState *gicdev;
    SysBusDevice *gicbus;

    for (int i = 0; i < ncpu; i++) {
        Object *o = object_new(cpu_type);
        if (object_property_find(o, "has_el3")) {
            object_property_set_bool(o, "has_el3", jb(cpu, "el3", true),
                                     &error_fatal);
        }
        if (object_property_find(o, "has_el2")) {
            object_property_set_bool(o, "has_el2", jb(cpu, "el2", false),
                                     &error_fatal);
        }
        if (object_property_find(o, "rvbar")) {
            object_property_set_int(o, "rvbar", ju(cpu, "reset_vector", 0),
                                    &error_fatal);
        }
        if (ju(cpu, "timer_hz", 0) && object_property_find(o, "cntfrq")) {
            object_property_set_int(o, "cntfrq", ju(cpu, "timer_hz", 0),
                                    &error_fatal);
        }
        object_property_set_link(o, "memory", OBJECT(sysmem), &error_abort);
        qdev_realize(DEVICE(o), NULL, &error_fatal);
        object_unref(o);
    }

    if (ju(gic, "version", 2) != 2) {
        error_report("eac: only GICv2 is supported by this prototype");
        exit(1);
    }
    gicdev = qdev_new(gic_class_name());
    qdev_prop_set_uint32(gicdev, "revision", 2);
    qdev_prop_set_uint32(gicdev, "num-cpu", ncpu);
    qdev_prop_set_uint32(gicdev, "num-irq", nspi + 32);
    qdev_prop_set_bit(gicdev, "has-security-extensions", false);
    gicbus = SYS_BUS_DEVICE(gicdev);
    sysbus_realize_and_unref(gicbus, &error_fatal);
    sysbus_mmio_map(gicbus, 0, ju(gic, "dist_base", 0));
    sysbus_mmio_map(gicbus, 1, ju(gic, "cpu_base", 0));

    for (int i = 0; i < ncpu; i++) {
        DeviceState *cpudev = DEVICE(qemu_get_cpu(i));
        int ppibase = nspi + i * 32;
        /* architected timer PPIs (SBSA defaults) */
        qdev_connect_gpio_out(cpudev, GTIMER_PHYS,
                              qdev_get_gpio_in(gicdev, ppibase + 30));
        qdev_connect_gpio_out(cpudev, GTIMER_VIRT,
                              qdev_get_gpio_in(gicdev, ppibase + 27));
        qdev_connect_gpio_out(cpudev, GTIMER_HYP,
                              qdev_get_gpio_in(gicdev, ppibase + 26));
        qdev_connect_gpio_out(cpudev, GTIMER_SEC,
                              qdev_get_gpio_in(gicdev, ppibase + 29));
        sysbus_connect_irq(gicbus, i, qdev_get_gpio_in(cpudev, ARM_CPU_IRQ));
        sysbus_connect_irq(gicbus, i + ncpu,
                           qdev_get_gpio_in(cpudev, ARM_CPU_FIQ));
    }

    add_peripherals(chip, gic_lookup, gicdev);

    cms->binfo.board_id = -1;
    arm_load_kernel(ARM_CPU(first_cpu), ms, &cms->binfo);
}

/* ---- host -> emulator events ("eac-async" chardev) ----------------
 * The PC sends {"bus":"EXTI","op":"poll"} when a host model changed its
 * interrupt lines on its own (a button press, a sensor's data-ready). The
 * emulator then asks that model for its line levels over the main bridge. */
static CharBackend ce_async_be;
static GString *ce_async_buf;

static int ce_async_can_read(void *opaque)
{
    return 4096;
}

static void ce_async_read(void *opaque, const uint8_t *buf, int size)
{
    for (int i = 0; i < size; i++) {
        if (buf[i] != '\n') {
            g_string_append_c(ce_async_buf, buf[i]);
            continue;
        }
        if (ce_async_buf->len) {
            QObject *o = qobject_from_json(ce_async_buf->str, NULL);
            QDict *d = o ? qobject_to(QDict, o) : NULL;
            const char *bus = d ? qdict_get_try_str(d, "bus") : NULL;
            if (bus) {
                eac_host_poll(bus);
            } else {
                warn_report("eac: bad host event '%s'", ce_async_buf->str);
            }
            qobject_unref(o);
        }
        g_string_truncate(ce_async_buf, 0);
    }
}

static void ce_async_attach(void)
{
    Chardev *chr = qemu_chr_find("eac-async");

    if (!chr) {
        return;
    }
    ce_async_buf = g_string_new(NULL);
    qemu_chr_fe_init(&ce_async_be, chr, &error_fatal);
    qemu_chr_fe_set_handlers(&ce_async_be, ce_async_can_read, ce_async_read,
                             NULL, NULL, NULL, NULL, true);
}

static void eac_init(MachineState *ms)
{
    EacMachineState *cms = EAC_MACHINE(ms);
    g_autofree char *text = NULL;
    g_autoptr(GError) gerr = NULL;
    Error *err = NULL;
    QObject *obj;
    QDict *chip, *cpu;
    const char *family;

    if (!cms->spec) {
        error_report("eac: give the chip description with "
                     "-M eac,spec=<chip.emu.json>");
        exit(1);
    }
    if (!g_file_get_contents(cms->spec, &text, NULL, &gerr)) {
        error_report("eac: cannot read %s: %s", cms->spec, gerr->message);
        exit(1);
    }
    obj = qobject_from_json(text, &err);
    if (!obj) {
        error_report_err(err);
        exit(1);
    }
    chip = qobject_to(QDict, obj);
    cpu = qdict_get_qdict(chip, "cpu");
    family = js(cpu, "family", "m");

    add_memory(get_system_memory(), chip, js(chip, "name", "chip"), cms);
    if (!strcmp(family, "m")) {
        init_m(cms, chip, cpu);
    } else {
        init_a(cms, chip, cpu);
    }
    ce_async_attach();
    /* descriptors are referenced by devices; keep the spec alive */
}

static char *eac_get_spec(Object *obj, Error **errp)
{
    return g_strdup(EAC_MACHINE(obj)->spec);
}

static void eac_set_spec(Object *obj, const char *v, Error **errp)
{
    EacMachineState *cms = EAC_MACHINE(obj);
    g_free(cms->spec);
    cms->spec = g_strdup(v);
}

static char *eac_get_flash(Object *obj, Error **errp)
{
    return g_strdup(EAC_MACHINE(obj)->flash);
}

static void eac_set_flash(Object *obj, const char *v, Error **errp)
{
    EacMachineState *cms = EAC_MACHINE(obj);
    g_free(cms->flash);
    cms->flash = g_strdup(v);
}

static void eac_class_init(ObjectClass *oc, void *data)
{
    MachineClass *mc = MACHINE_CLASS(oc);

    mc->desc = "eac: SoC built at runtime from a chip description";
    mc->init = eac_init;
    mc->max_cpus = 8;
    mc->default_ram_size = 0;
    mc->default_ram_id = NULL;
    object_class_property_add_str(oc, "spec", eac_get_spec,
                                  eac_set_spec);
    object_class_property_set_description(oc, "spec",
        "Path to chip.emu.json generated by `eac gen`");
    object_class_property_add_str(oc, "flash", eac_get_flash,
                                  eac_set_flash);
    object_class_property_set_description(oc, "flash",
        "Raw image loaded into the boot flash (see `eac flash`)");
}

static const TypeInfo eac_machine_info = {
    .name = TYPE_EAC_MACHINE,
    .parent = TYPE_MACHINE,
    .instance_size = sizeof(EacMachineState),
    .class_init = eac_class_init,
};

static void eac_machine_register(void)
{
    type_register_static(&eac_machine_info);
}
type_init(eac_machine_register)
