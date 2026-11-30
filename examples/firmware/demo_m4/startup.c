/* DM4100 (Cortex-M4) startup: vector table + reset handler.
 * Works with GCC (linker symbols) and Arm Compiler 5/6 (__main scatter-load). */
#include <stdint.h>

extern int main(void);
void Reset_Handler(void);
void Default_Handler(void);
void TIMER0_IRQHandler(void);

#if defined(__ARMCC_VERSION)
extern uint32_t Image$$ARM_LIB_STACK$$ZI$$Limit[];
#define STACK_TOP ((void *)Image$$ARM_LIB_STACK$$ZI$$Limit)
extern void __main(void);
#else
extern uint32_t _estack[], _sidata[], _sdata[], _edata[], _sbss[], _ebss[];
#define STACK_TOP ((void *)_estack)
#endif

#define NUM_IRQ 32

__attribute__((section(".vectors"), used))
void *const vector_table[16 + NUM_IRQ] = {
    STACK_TOP,
    (void *)Reset_Handler,
    (void *)Default_Handler,   /* NMI        */
    (void *)Default_Handler,   /* HardFault  */
    (void *)Default_Handler,   /* MemManage  */
    (void *)Default_Handler,   /* BusFault   */
    (void *)Default_Handler,   /* UsageFault */
    0, 0, 0, 0,
    (void *)Default_Handler,   /* SVC        */
    (void *)Default_Handler,   /* DebugMon   */
    0,
    (void *)Default_Handler,   /* PendSV     */
    (void *)Default_Handler,   /* SysTick    */
    [16 + TIMER0_IRQn] = (void *)TIMER0_IRQHandler,
};

void Reset_Handler(void)
{
#if defined(__ARMCC_VERSION)
    __main();                       /* scatter-load, then calls main() */
#else
    uint32_t *s = _sidata, *d = _sdata;
    while (d < _edata) *d++ = *s++;
    for (d = _sbss; d < _ebss;) *d++ = 0;
    main();
#endif
    for (;;)
        ;
}

void Default_Handler(void)
{
    for (;;)
        ;
}
