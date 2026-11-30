# EAC shared firmware build rules: one Makefile for GCC, Arm Compiler 6 and Arm Compiler 5.
#
#   eac build [--toolchain gcc|armclang|armcc]      (passes everything below)
#   make TOOLCHAIN=armclang TOOLCHAIN_PATH=<bin> CHIP=<name> CHIP_INC=<dir> EAC_MK=<this file>
#
# The firmware Makefile sets, then includes $(EAC_MK):
#   ARCH     m (Cortex-M) | a32 (Cortex-A, AArch32) | a64 (Cortex-A, AArch64)
#   CPU      cortex-m4, cortex-a53, ...
#   SRCS     .c and .S files (searched in . and $(SRC_DIRS))
#   LDSCRIPT GNU linker script         (gcc)
#   SCATTER  armlink scatter file      (armclang, armcc)
#   ENTRY    entry symbol (Reset_Handler / _start)
#   KEEP     symbols armlink must not remove even if unreferenced (the vector table)
# Optional: EXTRA_CFLAGS, SRC_DIRS, OUT (default build).
#
# Switching TOOLCHAIN rebuilds everything (a stamp file records the last one), so a
# stale GCC object never ends up in an Arm Compiler image or the other way round.
TOOLCHAIN ?= gcc
OUT ?= build
TP := $(if $(TOOLCHAIN_PATH),$(TOOLCHAIN_PATH)/,)
COMMON_CFLAGS = -I. $(addprefix -I,$(SRC_DIRS)) -I$(CHIP_INC)
CHIP_HDR = $(CHIP_INC)/$(CHIP)_regs.h

ifeq ($(TOOLCHAIN),gcc)
  ifeq ($(ARCH),a64)
    CROSS ?= $(shell command -v aarch64-none-elf-gcc >/dev/null 2>&1 && echo aarch64-none-elf- || echo aarch64-linux-gnu-)
    # .eh_frame is discarded by the linker script; keep unwind info in .debug_frame for GDB
    ARCHFLAGS = -mcpu=$(CPU) -mstrict-align -mgeneral-regs-only -fno-pie -no-pie -static \
                -fno-asynchronous-unwind-tables -fno-unwind-tables
  else ifeq ($(ARCH),a32)
    CROSS ?= arm-none-eabi-
    ARCHFLAGS = -mcpu=$(CPU) -marm -mfloat-abi=soft
  else
    CROSS ?= arm-none-eabi-
    ARCHFLAGS = -mcpu=$(CPU) -mthumb -mfloat-abi=soft
  endif
  CC = $(TP)$(CROSS)gcc
  CFLAGS = $(ARCHFLAGS) -O2 -g -ffreestanding -fno-builtin -fno-stack-protector -Wall \
           -include $(CHIP_HDR) $(COMMON_CFLAGS) $(EXTRA_CFLAGS)
  ASFLAGS = $(CFLAGS)
  LINK = $(CC) $(CFLAGS) -nostdlib -nostartfiles -Wl,--build-id=none -T $(LDSCRIPT) -Wl,-Map=$(OUT)/fw.map -o $@ $(OBJS) -lgcc
else ifeq ($(TOOLCHAIN),armclang)
  ifeq ($(ARCH),a64)
    TARGET = --target=aarch64-arm-none-eabi -mcpu=$(CPU) -mstrict-align -mgeneral-regs-only
  else ifeq ($(ARCH),a32)
    TARGET = --target=arm-arm-none-eabi -mcpu=$(CPU) -marm -mfloat-abi=soft
  else
    TARGET = --target=arm-arm-none-eabi -mcpu=$(CPU) -mthumb -mfloat-abi=soft
  endif
  CC = $(TP)armclang
  CFLAGS = $(TARGET) -O2 -g -ffreestanding -Wall -include $(CHIP_HDR) \
           $(COMMON_CFLAGS) $(EXTRA_CFLAGS)
  ASFLAGS = $(CFLAGS)
  LINK = $(TP)armlink --scatter=$(SCATTER) --entry=$(ENTRY) $(addprefix --keep=,$(KEEP)) \
         --map --list=$(OUT)/fw.map -o $@ $(OBJS)
else ifeq ($(TOOLCHAIN),armcc)
  ifeq ($(ARCH),a64)
    $(error armcc (Arm Compiler 5) cannot build AArch64; use TOOLCHAIN=armclang)
  endif
  ifneq ($(filter cortex-m23 cortex-m33 cortex-m35p cortex-m55 cortex-m85,$(CPU)),)
    $(error armcc (Arm Compiler 5) does not support Armv8-M/Armv8.1-M ($(CPU)); use TOOLCHAIN=armclang)
  endif
  CC = $(TP)armcc
  CFLAGS = --cpu=$(CPU) $(if $(filter a32,$(ARCH)),--arm,--thumb) --c99 -O2 -g \
           --preinclude=$(CHIP_HDR) $(COMMON_CFLAGS) $(EXTRA_CFLAGS)
  ASFLAGS = $(CFLAGS)
  LINK = $(TP)armlink --cpu=$(CPU) --scatter=$(SCATTER) --entry=$(ENTRY) $(addprefix --keep=,$(KEEP)) \
         --map --list=$(OUT)/fw.map -o $@ $(OBJS)
else
  $(error unknown TOOLCHAIN '$(TOOLCHAIN)': use gcc, armclang or armcc)
endif

OBJS = $(addprefix $(OUT)/,$(notdir $(SRCS:.c=.o)))
OBJS := $(OBJS:.S=.o)
vpath %.c . $(SRC_DIRS)
vpath %.S . $(SRC_DIRS)

# rebuild everything when the toolchain (or its path) changes
TC_STAMP := $(OUT)/.toolchain
TC_ID := $(TOOLCHAIN) $(TOOLCHAIN_PATH)
ifneq ($(TC_ID),$(shell cat $(TC_STAMP) 2>/dev/null))
  $(shell mkdir -p $(OUT) && echo '$(TC_ID)' > $(TC_STAMP))
endif

all: $(OUT)/fw.elf

$(OUT)/%.o: %.c $(TC_STAMP) $(wildcard $(CHIP_HDR)) | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@

$(OUT)/%.o: %.S $(TC_STAMP) $(wildcard $(CHIP_HDR)) | $(OUT)
	$(CC) $(ASFLAGS) -c $< -o $@

$(OUT)/fw.elf: $(OBJS) $(TC_STAMP) $(if $(filter gcc,$(TOOLCHAIN)),$(LDSCRIPT),$(SCATTER))
	$(LINK)

$(OUT):
	mkdir -p $(OUT)

clean:
	rm -rf $(OUT)/*.o $(OUT)/fw.elf $(OUT)/fw.map $(TC_STAMP)

.PHONY: all clean
