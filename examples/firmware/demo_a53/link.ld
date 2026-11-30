/* DA5300 GNU linker script: code in XIP NOR @0x0, data/stack in SRAM @0x04000000 */
MEMORY
{
    NOR  (rx)  : ORIGIN = 0x00000000, LENGTH = 16M
    SRAM (rwx) : ORIGIN = 0x04000000, LENGTH = 256K
}
ENTRY(_start)
SECTIONS
{
    .text : { KEEP(*(.text.boot)) *(.text*) *(.rodata*) . = ALIGN(8); } > NOR
    .data : { __data_start = .; *(.data*) . = ALIGN(8); __data_end = .; } > SRAM AT > NOR
    __data_load = LOADADDR(.data);
    .bss (NOLOAD) : { __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(8); __bss_end = .; } > SRAM
    __stack_top = ORIGIN(SRAM) + LENGTH(SRAM);
    /DISCARD/ : { *(.note*) *(.eh_frame*) *(.comment) }
}
