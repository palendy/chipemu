"""eac new-fw: a firmware project for a chip, ready for `eac build && eac test`.

Everything comes from the chip description, so the project is right for this chip:
  - memory map  -> link.ld (GCC) and <chip>.sct (armlink), the same layout in both
  - interrupts  -> startup vector table with a weak <PERIPH>_IRQHandler per line
  - console     -> a putc for the chip's UART, from its model and role bindings,
                   with the UART's clock gate turned on first when it has one
  - Makefile    -> includes eac's shared rules: gcc, armclang and armcc from one file
  - tests       -> tests/test_hello.py boots the image and waits for the banner
Files that exist are never overwritten.
"""
from __future__ import annotations

import os

from . import image
from .roles import UART_MODELS

A64 = {"cortex-a35", "cortex-a53", "cortex-a55", "cortex-a57", "cortex-a72", "cortex-a76"}


def _ram(emu, flash):
    rams = [m for m in emu["memory"] if m["kind"] == "ram" and m is not flash]
    if not rams:
        raise ValueError("chip has no RAM region for data and stack")
    return rams[0]


def _reg_name(p, reg1):
    return p["regs"][reg1 - 1]["name"]


def _bit_in(mask_from, bit, mask_to):
    """bit (a one-bit mask) inside mask_from -> the bit at the same position in mask_to."""
    pos = [i for i in range(32) if mask_from >> i & 1].index(bit.bit_length() - 1)
    return 1 << [i for i in range(32) if mask_to >> i & 1][pos]


def _clock_on(emu, p):
    """C lines that open the UART's clock gate (write the enable bit, wait for ready)."""
    g = p.get("gate")
    if not g:
        return []
    o = next(q for q in emu["peripherals"] if q["name"] == g["p"])
    reg = o["regs"][g["reg1"] - 1]
    lines = []
    if reg["wmask"] & g["mask"]:
        lines.append(f"    {o['name']}_{reg['name']} |= 0x{g['mask']:X}u;   /* {p['name']} clock on */")
        return lines
    for m in o.get("mirrors", []):            # read-only ready bit that follows an enable bit
        if m[0] == g["reg1"] and m[1] & g["mask"]:
            src = o["regs"][m[2] - 1]
            bit = _bit_in(m[1], g["mask"], m[3])
            lines.append(f"    {o['name']}_{src['name']} |= 0x{bit:X}u;   /* {p['name']} clock on */")
            lines.append(f"    while (!({o['name']}_{reg['name']} & 0x{g['mask']:X}u))   /* ...and ready */")
            lines.append("        ;")
            return lines
    lines.append(f"    /* TODO: {p['name']} is clock-gated by {o['name']}.{reg['name']} "
                 f"(mask 0x{g['mask']:X}), which firmware cannot write directly */")
    return lines


def _console(emu):
    """(uart peripheral or None, C code for con_init/con_putc)."""
    uarts = [p for p in emu["peripherals"] if p["model"] in UART_MODELS]
    if not uarts:
        return None, ("static void con_init(void) { }\n"
                      "static void con_putc(char c) { (void)c; }   /* chip has no UART model */\n")
    p = uarts[0]
    n, init = p["name"], _clock_on(emu, p)
    if p["model"] == "pl011":
        init.append(f"    *(volatile uint32_t *)({n}_BASE + 0x30u) = 0x301u;   /* UARTCR: UARTEN|TXE|RXE */")
        put = (f"    while (*(volatile uint32_t *)({n}_BASE + 0x18u) & 0x20u)   /* FR.TXFF */\n        ;\n"
               f"    *(volatile uint32_t *)({n}_BASE + 0x00u) = (uint8_t)c;      /* DR */\n")
    elif p["model"] == "ns16550":
        sh = p.get("reg_shift", 0)
        t = "uint8_t" if sh == 0 else "uint32_t"
        r = lambda i: f"*(volatile {t} *)({n}_BASE + 0x{i << sh:X}u)"
        init += [f"#ifdef {n}_CLOCK_HZ   /* 115200 8N1; the emulator ignores the divisor, silicon and RTL do not */",
                 f"    {{ uint32_t d = ({n}_CLOCK_HZ + 8u * 115200u) / (16u * 115200u);",
                 f"      {r(3)} = 0x83u;   /* LCR: DLAB, 8 bits */",
                 f"      {r(0)} = (uint8_t)d;   /* DLL */",
                 f"      {r(1)} = (uint8_t)(d >> 8);   /* DLM */",
                 f"      {r(3)} = 0x03u; }}   /* LCR: 8N1 */",
                 "#endif"]
        put = (f"    while (!(*(volatile {t} *)({n}_BASE + 0x{5 << sh:X}u) & 0x20u))   /* LSR.THRE */\n"
               f"        ;\n"
               f"    *(volatile {t} *)({n}_BASE + 0x0u) = (uint8_t)c;            /* THR */\n")
    else:
        b = p["bind"]
        ti, tm = b["tx_data"][:2]
        put = ""
        if "tx_ready" in b:
            ri, rm = b["tx_ready"][:2]
            inv = len(b["tx_ready"]) > 2 and b["tx_ready"][2]
            cond = f"({n}_{_reg_name(p, ri)} & 0x{rm:X}u)"
            put += f"    while ({cond if inv else '!' + cond})   /* tx_ready */\n        ;\n"
        put += f"    {n}_{_reg_name(p, ti)} = (uint8_t)c;   /* tx_data */\n"
    code = ("static void con_init(void)\n{\n" + "".join(x + "\n" for x in init) + "}\n\n"
            "static void con_putc(char c)\n{\n" + put + "}\n")
    return p, code


def _irqs(emu):
    out = {}
    for p in emu["peripherals"]:
        irq = p.get("irq")
        for k, i in enumerate(irq if isinstance(irq, list) else [irq] if irq is not None else []):
            out.setdefault(int(i), f"{p['name']}{'_' + str(k) if k else ''}_IRQHandler")
    return out


def files(emu, chip_rel):
    name, cpu = emu["name"], emu["cpu"]
    core, family = cpu["core"], cpu["family"]
    arch = "m" if family == "m" else ("a64" if core in A64 else "a32")
    flash = image.boot_flash(emu)
    ram = _ram(emu, flash)
    stack = 0x1000 if arch == "m" else 0x4000
    stack = min(stack, ram["size"] // 4)
    uart, console = _console(emu)
    entry = "Reset_Handler" if arch == "m" else "_start"
    f = {}

    f["eac.yaml"] = f"""# eac project file (eac new-fw). Build, download, run and test on the emulated {name}.
chip: {chip_rel}
toolchain: gcc            # gcc | armclang | armcc  (or --toolchain / EAC_TOOLCHAIN)
toolchain_path: ""        # bin directory if the compiler is not on PATH, e.g. C:/Keil_v5/ARM/ARMCLANG/bin
build: make
firmware: build/fw.elf
devices: devices.py       # what hangs off the chip's buses on the virtual board
tests: tests/test_*.py
"""
    f["Makefile"] = f"""# {name} firmware. `eac build` regenerates the register header and passes TOOLCHAIN,
# TOOLCHAIN_PATH, CHIP, CHIP_INC and EAC_MK (eac's shared rules for gcc, armclang and armcc).
CHIP     ?= {name}
CHIP_INC ?= build/eac
ARCH     = {arch}
CPU      = {core}
SRCS     = {'startup.c' if arch == 'm' else 'start.S'} main.c
LDSCRIPT = link.ld
SCATTER  = {name}.sct
ENTRY    = {entry}
KEEP     = {'vector_table' if arch == 'm' else ''}
EAC_MK  ?= $(error build with `eac build`, or pass EAC_MK=<eac package>/data/toolchain.mk)
include $(EAC_MK)
"""
    ram_end = ram["base"] + ram["size"]
    f["link.ld"] = f"""/* {name} GNU linker script (eac new-fw): code in {flash['name']}, data and stack in {ram['name']}. */
MEMORY
{{
    {flash['name']} (rx)  : ORIGIN = 0x{flash['base']:08X}, LENGTH = 0x{flash['size']:X}
    {ram['name']} (rwx) : ORIGIN = 0x{ram['base']:08X}, LENGTH = 0x{ram['size']:X}
}}
ENTRY({entry})
SECTIONS
{{
    .text : {{
        KEEP(*({'.vectors' if arch == 'm' else '.text.boot'}))
        *(.text*) *(.rodata*)
        . = ALIGN(8);
    }} > {flash['name']}
    __data_load = LOADADDR(.data);
    .data : {{ __data_start = .; *(.data*) . = ALIGN(8); __data_end = .; }} > {ram['name']} AT > {flash['name']}
    .bss (NOLOAD) : {{ __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(8); __bss_end = .; }} > {ram['name']}
    __stack_top = ORIGIN({ram['name']}) + LENGTH({ram['name']});
    ASSERT(__bss_end <= __stack_top - 0x{stack:X}, "data and bss run into the stack")
    /DISCARD/ : {{ *(.ARM.exidx*) *(.eh_frame*) *(.note*) }}
}}
"""
    f[f"{name}.sct"] = f"""; {name} scatter file for armlink (Arm Compiler 5/6, eac new-fw). Same layout as link.ld.
LR_{flash['name']} 0x{flash['base']:08X} 0x{flash['size']:08X} {{
  ER_{flash['name']} 0x{flash['base']:08X} 0x{flash['size']:08X} {{
    *({'.vectors' if arch == 'm' else '.text.boot'}, +FIRST)
    *(+RO)
  }}
  RW_{ram['name']} 0x{ram['base']:08X} 0x{ram['size'] - stack:08X} {{
    *(+RW +ZI)
  }}
  ARM_LIB_STACK 0x{ram_end:08X} EMPTY -0x{stack:X} {{ }}   ; stack at the top of {ram['name']}
}}
"""
    if arch == "m":
        irqs = _irqs(emu)
        nirq = cpu.get("nvic_irqs", 32)
        handlers = sorted(set(irqs.values()))
        f["startup.c"] = "\n".join([
            f"/* {name} ({core}) startup (eac new-fw): vector table + reset handler.",
            " * Builds with GCC (link.ld symbols) and Arm Compiler 5/6 (__main scatter-load). */",
            "#include <stdint.h>",
            "",
            "extern int main(void);",
            "void Reset_Handler(void);",
            "void Default_Handler(void);",
            *[f"void {h}(void) __attribute__((weak, alias(\"Default_Handler\")));" for h in handlers],
            "",
            "#if defined(__ARMCC_VERSION)",
            "extern uint32_t Image$$ARM_LIB_STACK$$ZI$$Limit[];",
            "#define STACK_TOP ((void *)Image$$ARM_LIB_STACK$$ZI$$Limit)",
            "extern void __main(void);",
            "#else",
            "extern uint32_t __stack_top[], __data_load[], __data_start[], __data_end[], __bss_start[], __bss_end[];",
            "#define STACK_TOP ((void *)__stack_top)",
            "#endif",
            "",
            f"#define NUM_IRQ {nirq}",
            "",
            "__attribute__((section(\".vectors\"), used))",
            "void *const vector_table[16 + NUM_IRQ] = {",
            "    [0]  = STACK_TOP,",
            "    [1]  = (void *)Reset_Handler,",
            "    [2]  = (void *)Default_Handler,   /* NMI        */",
            "    [3]  = (void *)Default_Handler,   /* HardFault  */",
            "    [4]  = (void *)Default_Handler,   /* MemManage  */",
            "    [5]  = (void *)Default_Handler,   /* BusFault   */",
            "    [6]  = (void *)Default_Handler,   /* UsageFault */",
            "    [11] = (void *)Default_Handler,   /* SVC        */",
            "    [12] = (void *)Default_Handler,   /* DebugMon   */",
            "    [14] = (void *)Default_Handler,   /* PendSV     */",
            "    [15] = (void *)Default_Handler,   /* SysTick    */",
            *[f"    [16 + {i}] = (void *){h}," for i, h in sorted(irqs.items()) if i < nirq],
            "};",
            "",
            "void Reset_Handler(void)",
            "{",
            "#if defined(__ARMCC_VERSION)",
            "    __main();                          /* scatter-load RW/ZI, then main() */",
            "#else",
            "    uint32_t *s = __data_load, *d = __data_start;",
            "    while (d < __data_end) *d++ = *s++;",
            "    for (d = __bss_start; d < __bss_end;) *d++ = 0;",
            "    main();",
            "#endif",
            "    for (;;)",
            "        ;",
            "}",
            "",
            "void Default_Handler(void)",
            "{",
            "    for (;;)",
            "        ;",
            "}",
            "",
        ])
    elif arch == "a64":
        f["start.S"] = f"""/* {name} ({core}, AArch64) reset code (eac new-fw): core 0 runs main, others park. */
    .section .text.boot, "ax"
    .global _start
_start:
    mrs     x0, mpidr_el1
    and     x0, x0, #0xff
    cbnz    x0, park
#if defined(__ARMCC_VERSION)
    ldr     x0, =Image$$ARM_LIB_STACK$$ZI$$Limit
#else
    ldr     x0, =__stack_top
#endif
    mov     sp, x0
    mrs     x0, CurrentEL
    cmp     x0, #(3 << 2)
    b.ne    1f
    msr     cptr_el3, xzr            /* no FP/SIMD traps at EL3 */
1:
#if defined(__ARMCC_VERSION)
    bl      __main                   /* Arm Compiler: scatter-load + main */
#else
    ldr     x0, =__data_load
    ldr     x1, =__data_start
    ldr     x2, =__data_end
2:  cmp     x1, x2
    b.hs    3f
    ldr     x3, [x0], #8
    str     x3, [x1], #8
    b       2b
3:  ldr     x1, =__bss_start
    ldr     x2, =__bss_end
4:  cmp     x1, x2
    b.hs    5f
    str     xzr, [x1], #8
    b       4b
5:  bl      main
#endif
park:
    wfe
    b       park
"""
    else:
        f["start.S"] = f"""/* {name} ({core}, AArch32) reset code (eac new-fw): core 0 runs main, others park. */
    .section .text.boot, "ax"
    .arm
    .global _start
_start:
    mrc     p15, 0, r0, c0, c0, 5    /* MPIDR */
    ands    r0, r0, #0xff
    bne     park
#if defined(__ARMCC_VERSION)
    ldr     sp, =Image$$ARM_LIB_STACK$$ZI$$Limit
    bl      __main                   /* Arm Compiler: scatter-load + main */
#else
    ldr     sp, =__stack_top
    ldr     r0, =__data_load
    ldr     r1, =__data_start
    ldr     r2, =__data_end
1:  cmp     r1, r2
    ldrlo   r3, [r0], #4
    strlo   r3, [r1], #4
    blo     1b
    ldr     r1, =__bss_start
    ldr     r2, =__bss_end
    mov     r3, #0
2:  cmp     r1, r2
    strlo   r3, [r1], #4
    blo     2b
    bl      main
#endif
park:
    wfe
    b       park
"""
    banner = f"hello from {name}"
    f["main.c"] = f"""/* {name} first firmware (eac new-fw): prints a banner on {uart['name'] if uart else 'no UART'}.
 * Register names come from build/eac/{name}_regs.h (pre-included by the Makefile). */
#include <stdint.h>

{console}
static void con_puts(const char *s)
{{
    while (*s) {{
        if (*s == '\\n')
            con_putc('\\r');
        con_putc(*s++);
    }}
}}

int main(void)
{{
    con_init();
    con_puts("{banner}\\n");
    for (;;)
        ;
}}
"""
    f["devices.py"] = f"""\"\"\"Virtual board for {name}: what hangs off the chip's buses (eac new-fw).

Return {{peripheral name: device}}; see eac.host.devices (I2CEeprom, SPINorFlash,
EMMC, GPIOPort, ...) and docs/guide for writing your own.
\"\"\"


def make_devices():
    return {{}}
"""
    expect = (f'        emu.uart.expect(r"{banner}", timeout=10)\n' if uart else
              "        pass  # chip has no UART model: add a check that fits your board\n")
    f["tests/test_hello.py"] = f"""\"\"\"First test (eac new-fw): the firmware boots on the emulated {name} and prints its banner.\"\"\"
from eac.host import Emulator


def test_boots_and_prints_banner(project):
    with Emulator(project.chip, firmware=project.p("firmware"), devices=project.devices(),
                  build_dir=project.build_dir) as emu:
{expect}"""
    return f, {"arch": arch, "uart": uart and uart["name"], "flash": flash["name"], "ram": ram["name"]}


def write(emu, chip_yaml, outdir):
    os.makedirs(outdir, exist_ok=True)
    try:
        chip_rel = os.path.relpath(os.path.abspath(chip_yaml), os.path.abspath(outdir))
    except ValueError:          # Windows: another drive
        chip_rel = os.path.abspath(chip_yaml)
    chip_rel = chip_rel.replace(os.sep, "/")
    fs, info = files(emu, chip_rel)
    written, kept = [], []
    for rel, text in fs.items():
        path = os.path.join(outdir, rel)
        if os.path.exists(path):
            kept.append(rel)
            continue
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        written.append(rel)
    return written, kept, info
