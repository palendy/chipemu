/* DM4100 platform hooks: DEMO_UART console + NVIC. */
#include "platform.h"
#include "drivers.h"

#define NVIC_ISER0 (*(volatile uint32_t *)0xE000E100u)

void plat_init(void)
{
    UART0_CTRL = UART0_CTRL_EN_Msk;
}

void plat_putc(char c)
{
    while (!(UART0_STAT & UART0_STAT_TXE_Msk))
        ;
    UART0_DATA = (uint8_t)c;
}

int plat_getc(void)
{
    if (!(UART0_STAT & UART0_STAT_RXNE_Msk))
        return -1;
    return UART0_DATA & 0xFF;
}

void plat_irq_enable(int irq)
{
    NVIC_ISER0 = 1u << irq;
    __asm volatile("cpsie i" ::: "memory");
}

void plat_wfi(void) { __asm volatile("wfi"); }

void TIMER0_IRQHandler(void) { timer0_isr(); }
