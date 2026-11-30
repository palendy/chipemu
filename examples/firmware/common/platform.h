/* Board hooks each chip port implements (see demo_m4/, demo_a53/). */
#ifndef PLATFORM_H
#define PLATFORM_H
#include <stdint.h>

void plat_init(void);
void plat_putc(char c);
int  plat_getc(void);              /* -1 when no byte is waiting */
void plat_irq_enable(int irq);     /* NVIC IRQn or GIC INTID      */
void plat_wfi(void);

/* called from the chip's interrupt dispatch */
void timer0_isr(void);
#endif
