# DM4100 demo firmware. Normally built through `eac build`, which passes
# TOOLCHAIN, TOOLCHAIN_PATH, CHIP and CHIP_INC (dir of the generated header).
CHIP     ?= demo_m4
CHIP_INC ?= build/eac
ARCH     = m
CPU      = cortex-m4
LDSCRIPT = link.ld
SCATTER  = dm4100.sct
ENTRY    = Reset_Handler
KEEP     = vector_table
SRCS     = startup.c platform.c app.c drivers.c
include ../common/toolchain.mk
