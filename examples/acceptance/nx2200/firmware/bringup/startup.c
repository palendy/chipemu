/* NX2200 (Cortex-M33) startup: vector table at 0x0 (datasheet section 2) + reset handler. */
#include <stdint.h>

extern int main(void);
void Reset_Handler(void);
void Default_Handler(void);
void TICK_IRQHandler(void);

extern uint32_t _estack[], _sidata[], _sdata[], _edata[], _sbss[], _ebss[];

#define NUM_IRQ 32   /* datasheet section 3: 32 external interrupt lines */

__attribute__((section(".vectors"), used))
void *const vector_table[16 + NUM_IRQ] = {
    [0]  = (void *)_estack,
    [1]  = (void *)Reset_Handler,
    [2]  = (void *)Default_Handler,   /* NMI         */
    [3]  = (void *)Default_Handler,   /* HardFault   */
    [4]  = (void *)Default_Handler,   /* MemManage   */
    [5]  = (void *)Default_Handler,   /* BusFault    */
    [6]  = (void *)Default_Handler,   /* UsageFault  */
    [7]  = (void *)Default_Handler,   /* SecureFault */
    [11] = (void *)Default_Handler,   /* SVC         */
    [12] = (void *)Default_Handler,   /* DebugMon    */
    [14] = (void *)Default_Handler,   /* PendSV      */
    [15] = (void *)Default_Handler,   /* SysTick     */
    [16 + UART0_IRQn] = (void *)Default_Handler,
    [16 + TICK_IRQn]  = (void *)TICK_IRQHandler,   /* datasheet section 3: IRQn 11 */
    [16 + TWI0_IRQn]  = (void *)Default_Handler,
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
