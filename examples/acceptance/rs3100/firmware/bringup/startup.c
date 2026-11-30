/* RS3100 (Cortex-M3) startup: vector table at 0x0 (rtl/arm/cm3_core.v:8) + reset handler. */
#include <stdint.h>

extern int main(void);
void Reset_Handler(void);
void Default_Handler(void);
void TIMER0_IRQHandler(void);

extern uint32_t _estack[], _sidata[], _sdata[], _edata[], _sbss[], _ebss[];

#define NUM_IRQ 32   /* rtl/rs3100_top.v:48 cm3_core #(.NUM_IRQ(32)) */

__attribute__((section(".vectors"), used))
void *const vector_table[16 + NUM_IRQ] = {
    [0]  = (void *)_estack,
    [1]  = (void *)Reset_Handler,
    [2]  = (void *)Default_Handler,   /* NMI (tied low, rtl/rs3100_top.v:52) */
    [3]  = (void *)Default_Handler,   /* HardFault   */
    [4]  = (void *)Default_Handler,   /* MemManage   */
    [5]  = (void *)Default_Handler,   /* BusFault: any address outside FLASH/SRAM/0x4000_xxxx (rs3100_top.v:10) */
    [6]  = (void *)Default_Handler,   /* UsageFault  */
    [11] = (void *)Default_Handler,   /* SVC         */
    [12] = (void *)Default_Handler,   /* DebugMon    */
    [14] = (void *)Default_Handler,   /* PendSV      */
    [15] = (void *)Default_Handler,   /* SysTick     */
    /* rtl/rs3100_top.v:12-13,52: IRQ0 TIMER0, IRQ1 UART0, IRQ2 I2C0, IRQ3 SPI0, IRQ4 GPIO0 */
    [16 + TIMER0_IRQn] = (void *)TIMER0_IRQHandler,
    [16 + UART0_IRQn]  = (void *)Default_Handler,
    [16 + I2C0_IRQn]   = (void *)Default_Handler,
    [16 + SPI0_IRQn]   = (void *)Default_Handler,
    [16 + GPIO0_IRQn]  = (void *)Default_Handler,
};

void Reset_Handler(void)
{
    uint32_t *s = _sidata, *d = _sdata;
    while (d < _edata) *d++ = *s++;
    for (d = _sbss; d < _ebss;) *d++ = 0;
    main();
    for (;;)
        ;
}

void Default_Handler(void)
{
    for (;;)
        ;
}
