/* RS3100 GNU linker script. rtl/rs3100_top.v:7-8: FLASH 256 KB @ 0x0000_0000
 * (boot, vector table at 0x0: rtl/arm/cm3_core.v:8), SRAM 64 KB @ 0x2000_0000. */
MEMORY
{
    FLASH (rx)  : ORIGIN = 0x00000000, LENGTH = 256K
    SRAM  (rwx) : ORIGIN = 0x20000000, LENGTH = 64K
}
ENTRY(Reset_Handler)
SECTIONS
{
    .text : {
        KEEP(*(.vectors))
        *(.text*) *(.rodata*)
        . = ALIGN(4);
    } > FLASH
    _sidata = LOADADDR(.data);
    .data : { _sdata = .; *(.data*) . = ALIGN(4); _edata = .; } > SRAM AT > FLASH
    .bss (NOLOAD) : { _sbss = .; *(.bss*) *(COMMON) . = ALIGN(4); _ebss = .; } > SRAM
    _estack = ORIGIN(SRAM) + LENGTH(SRAM);
}
