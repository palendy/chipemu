/* DA5300 platform hooks: PL011 console + GICv2 (GIC-400). */
#include "platform.h"
#include "drivers.h"

#define PL011(o)  REG(UART0_BASE, o)
#define UARTDR    0x000
#define UARTFR    0x018
#define UARTIBRD  0x024
#define UARTFBRD  0x028
#define UARTLCR_H 0x02C
#define UARTCR    0x030
#define FR_RXFE   (1u << 4)
#define FR_TXFF   (1u << 5)

#define GICD(o) REG(GICD_BASE, o)
#define GICC(o) REG(GICC_BASE, o)

void plat_init(void)
{
    PL011(UARTCR) = 0;
    PL011(UARTIBRD) = 13;            /* 115200 @ 24 MHz UARTCLK (no effect in emulation) */
    PL011(UARTFBRD) = 1;
    PL011(UARTLCR_H) = 3u << 5;      /* 8N1 */
    PL011(UARTCR) = (1u << 0) | (1u << 8) | (1u << 9);

    GICD(0x000) = 1;                 /* GICD_CTLR: enable           */
    GICC(0x004) = 0xFF;              /* GICC_PMR: allow all         */
    GICC(0x000) = 1;                 /* GICC_CTLR: enable           */
}

void plat_putc(char c)
{
    while (PL011(UARTFR) & FR_TXFF)
        ;
    PL011(UARTDR) = (uint8_t)c;
}

int plat_getc(void)
{
    if (PL011(UARTFR) & FR_RXFE)
        return -1;
    return PL011(UARTDR) & 0xFF;
}

void plat_irq_enable(int intid)
{
    volatile uint8_t *prio = (volatile uint8_t *)(GICD_BASE + 0x400);
    volatile uint8_t *tgt = (volatile uint8_t *)(GICD_BASE + 0x800);
    prio[intid] = 0xA0;
    tgt[intid] = 0x01;                               /* CPU0 */
    GICD(0x100 + (intid / 32) * 4) = 1u << (intid % 32);
    __asm volatile("msr daifclr, #2" ::: "memory");  /* unmask IRQ */
}

void plat_wfi(void) { __asm volatile("wfi"); }

void irq_handler(void)
{
    uint32_t iar = GICC(0x00C);
    uint32_t id = iar & 0x3FF;
    if (id == TIMER0_IRQn)
        timer0_isr();
    if (id < 1020)
        GICC(0x010) = iar;                           /* EOI */
}
