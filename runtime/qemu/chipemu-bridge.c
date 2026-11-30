/*
 * chipemu host bridge: lets a Python process on the PC play the role of
 * devices hanging off the chip's I2C / SPI / eMMC / GPIO pins.
 *
 * Wire format: one JSON object per line in each direction.
 *   emu  -> host : {"bus":"I2C0","op":"start","addr":80,"read":false}
 *   host -> emu  : {"ack":true}
 *
 * Attach with:  -chardev socket,id=chipemu,host=127.0.0.1,port=NNNN
 *
 * SPDX-License-Identifier: GPL-2.0-or-later
 */
#include "qemu/osdep.h"
#include "qapi/error.h"
#include "qapi/qmp/qjson.h"
#include "qapi/qmp/qobject.h"
#include "qemu/error-report.h"
#include "chardev/char.h"
#include "chardev/char-fe.h"
#include "chipemu.h"

static CharBackend ce_be;
static int ce_state; /* 0 = not probed, 1 = attached, -1 = absent/broken */

static bool ce_bridge_init(void)
{
    Chardev *chr;

    if (ce_state) {
        return ce_state > 0;
    }
    chr = qemu_chr_find("chipemu");
    if (!chr) {
        ce_state = -1;
        return false;
    }
    if (!qemu_chr_fe_init(&ce_be, chr, &error_fatal)) {
        ce_state = -1;
        return false;
    }
    ce_state = 1;
    return true;
}

bool chipemu_bridge_present(void)
{
    return ce_bridge_init();
}

QDict *chipemu_bridge_call(const char *bus, const char *fmt, ...)
{
    va_list ap;
    g_autofree char *body = NULL;
    g_autofree char *line = NULL;
    g_autoptr(GString) resp = NULL;
    Error *err = NULL;
    QObject *obj;
    QDict *dict;

    if (!ce_bridge_init()) {
        return NULL;
    }

    va_start(ap, fmt);
    body = g_strdup_vprintf(fmt, ap);
    va_end(ap);
    line = g_strdup_printf("{\"bus\":\"%s\",%s}\n", bus, body);

    if (qemu_chr_fe_write_all(&ce_be, (const uint8_t *)line,
                              strlen(line)) < 0) {
        warn_report("chipemu: bridge write failed, detaching bridge");
        ce_state = -1;
        return NULL;
    }

    resp = g_string_new(NULL);
    for (;;) {
        uint8_t c;
        int r = qemu_chr_fe_read_all(&ce_be, &c, 1);
        if (r <= 0) {
            warn_report("chipemu: bridge closed, detaching bridge");
            ce_state = -1;
            return NULL;
        }
        if (c == '\n') {
            break;
        }
        g_string_append_c(resp, c);
        if (resp->len > (4u << 20)) {
            warn_report("chipemu: bridge reply too long");
            ce_state = -1;
            return NULL;
        }
    }

    obj = qobject_from_json(resp->str, &err);
    if (!obj) {
        warn_report("chipemu: bad bridge reply '%s': %s", resp->str,
                    error_get_pretty(err));
        error_free(err);
        return NULL;
    }
    dict = qobject_to(QDict, obj);
    if (!dict) {
        warn_report("chipemu: bridge reply is not an object: %s", resp->str);
        qobject_unref(obj);
    }
    return dict;
}
