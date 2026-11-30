/* DA5300 (Cortex-A53, AArch64) reset code: runs at EL3 from XIP NOR at 0x0. */
    .section .text.boot, "ax"
    .global _start
_start:
    mrs     x0, mpidr_el1
    and     x0, x0, #0xff
    cbnz    x0, park                 /* secondary cores wait            */

#if defined(__ARMCC_VERSION)
    ldr     x0, =Image$$ARM_LIB_STACK$$ZI$$Limit   /* armlink: top of ARM_LIB_STACK */
#else
    ldr     x0, =__stack_top                       /* GNU ld: link.ld */
#endif
    mov     sp, x0
    ldr     x0, =vectors
    msr     vbar_el3, x0
    mrs     x0, scr_el3
    /* EL3-only firmware: take IRQ, FIQ and SError at EL3 (SCR_EL3.IRQ|FIQ|EA).
     * Routing only IRQ is just as valid on silicon and on QEMU, but Renode's
     * CPU (tlib) aborts on mixed routing at EL3, so route all three. */
    orr     x0, x0, #(7 << 1)
    msr     scr_el3, x0
    msr     cptr_el3, xzr
    isb

#if defined(__ARMCC_VERSION)
    bl      __main                   /* Arm Compiler: scatter-load + main */
#else
    ldr     x0, =__data_load
    ldr     x1, =__data_start
    ldr     x2, =__data_end
1:  cmp     x1, x2
    b.hs    2f
    ldr     x3, [x0], #8
    str     x3, [x1], #8
    b       1b
2:  ldr     x1, =__bss_start
    ldr     x2, =__bss_end
3:  cmp     x1, x2
    b.hs    4f
    str     xzr, [x1], #8
    b       3b
4:  bl      main
#endif
park:
    wfe
    b       park

/* ---- EL3 vector table: only "current EL, SP_ELx, IRQ" is used ---- */
    .balign 2048
vectors:
    .rept 5
    .balign 0x80
    b       unexpected
    .endr
    .balign 0x80                     /* +0x280: IRQ, current EL with SP_ELx */
    b       irq_entry
    .rept 10
    .balign 0x80
    b       unexpected
    .endr

unexpected:
    wfe
    b       unexpected

irq_entry:
    stp     x0, x1,   [sp, #-16]!
    stp     x2, x3,   [sp, #-16]!
    stp     x4, x5,   [sp, #-16]!
    stp     x6, x7,   [sp, #-16]!
    stp     x8, x9,   [sp, #-16]!
    stp     x10, x11, [sp, #-16]!
    stp     x12, x13, [sp, #-16]!
    stp     x14, x15, [sp, #-16]!
    stp     x16, x17, [sp, #-16]!
    stp     x18, x30, [sp, #-16]!
    bl      irq_handler
    ldp     x18, x30, [sp], #16
    ldp     x16, x17, [sp], #16
    ldp     x14, x15, [sp], #16
    ldp     x12, x13, [sp], #16
    ldp     x10, x11, [sp], #16
    ldp     x8, x9,   [sp], #16
    ldp     x6, x7,   [sp], #16
    ldp     x4, x5,   [sp], #16
    ldp     x2, x3,   [sp], #16
    ldp     x0, x1,   [sp], #16
    eret
