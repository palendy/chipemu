# The examples use EAC's shared build rules (eac/data/toolchain.mk); `eac build`
# passes EAC_MK, plain `make` finds it relative to this file.
EAC_MK ?= $(abspath $(dir $(lastword $(MAKEFILE_LIST)))../../../eac/data/toolchain.mk)
SRC_DIRS += ../common
include $(EAC_MK)
