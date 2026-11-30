# RS3100 bring-up firmware. Built through `eac build`, which regenerates the register
# header and passes TOOLCHAIN (gcc | armclang | armcc), TOOLCHAIN_PATH, CHIP, CHIP_INC
# and EAC_MK (eac's shared build rules).
CHIP     ?= rs3100
CHIP_INC ?= build/eac
ARCH     = m
CPU      = cortex-m3
SRCS     = startup.c main.c
LDSCRIPT = link.ld
SCATTER  = rs3100.sct
ENTRY    = Reset_Handler
KEEP     = vector_table
EXTRA_CFLAGS = $(if $(filter gcc,$(TOOLCHAIN)),-Wextra -Werror)
EAC_MK  ?= $(error build with `eac build`, or pass EAC_MK=<eac package>/data/toolchain.mk)
include $(EAC_MK)
