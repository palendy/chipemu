# DA5300 demo firmware (AArch64). Built through `eac build`.
CHIP     ?= demo_a53
CHIP_INC ?= build/eac
ARCH     = a64
CPU      = cortex-a53
LDSCRIPT = link.ld
SCATTER  = da5300.sct
ENTRY    = _start
SRCS     = start.S platform.c app.c drivers.c
include ../common/toolchain.mk
