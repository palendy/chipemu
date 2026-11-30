# Toolchain selection for chipemu example firmware.
#   make TOOLCHAIN=gcc|armclang|armcc [TOOLCHAIN_PATH=/opt/arm/bin]
# The chip port Makefile sets ARCH (m | a64), CPU, LDSCRIPT (GNU) and SCATTER (armlink).
TOOLCHAIN ?= gcc
TP := $(if $(TOOLCHAIN_PATH),$(TOOLCHAIN_PATH)/,)
COMMON_CFLAGS = -I. -I../common -I$(CHIP_INC)

ifeq ($(TOOLCHAIN),gcc)
  ifeq ($(ARCH),a64)
    CROSS ?= $(shell command -v aarch64-none-elf-gcc >/dev/null 2>&1 && echo aarch64-none-elf- || echo aarch64-linux-gnu-)
    # .eh_frame is discarded by the linker script; keep unwind info in .debug_frame for GDB
    ARCHFLAGS = -mcpu=$(CPU) -mstrict-align -mgeneral-regs-only -fno-pie -no-pie -static \
                -fno-asynchronous-unwind-tables -fno-unwind-tables
  else
    CROSS ?= arm-none-eabi-
    ARCHFLAGS = -mcpu=$(CPU) -mthumb -mfloat-abi=soft
  endif
  CC = $(TP)$(CROSS)gcc
  CFLAGS = $(ARCHFLAGS) -O2 -g -ffreestanding -fno-builtin -fno-stack-protector -Wall \
           -include $(CHIP_INC)/$(CHIP)_regs.h $(COMMON_CFLAGS) $(EXTRA_CFLAGS)
  ASFLAGS = $(CFLAGS)
  LINK = $(CC) $(CFLAGS) -nostdlib -nostartfiles -Wl,--build-id=none -T $(LDSCRIPT) -Wl,-Map=$(OUT)/fw.map -o $@ $^
else ifeq ($(TOOLCHAIN),armclang)
  ifeq ($(ARCH),a64)
    TARGET = --target=aarch64-arm-none-eabi -mcpu=$(CPU) -mstrict-align -mgeneral-regs-only
  else
    TARGET = --target=arm-arm-none-eabi -mcpu=$(CPU) -mthumb -mfloat-abi=soft
  endif
  CC = $(TP)armclang
  CFLAGS = $(TARGET) -O2 -g -ffreestanding -Wall -include $(CHIP_INC)/$(CHIP)_regs.h \
           $(COMMON_CFLAGS) $(EXTRA_CFLAGS)
  ASFLAGS = $(CFLAGS)
  LINK = $(TP)armlink --scatter=$(SCATTER) --entry=$(ENTRY) --map --list=$(OUT)/fw.map -o $@ $^
else ifeq ($(TOOLCHAIN),armcc)
  ifeq ($(ARCH),a64)
    $(error armcc (Arm Compiler 5) cannot build AArch64; use TOOLCHAIN=armclang)
  endif
  CC = $(TP)armcc
  CFLAGS = --cpu=$(CPU) --thumb --c99 -O2 -g --preinclude=$(CHIP_INC)/$(CHIP)_regs.h \
           $(COMMON_CFLAGS) $(EXTRA_CFLAGS)
  ASFLAGS = $(CFLAGS)
  LINK = $(TP)armlink --cpu=$(CPU) --scatter=$(SCATTER) --entry=$(ENTRY) --map --list=$(OUT)/fw.map -o $@ $^
else
  $(error unknown TOOLCHAIN '$(TOOLCHAIN)': use gcc, armclang or armcc)
endif

OUT ?= build
OBJS = $(addprefix $(OUT)/,$(notdir $(SRCS:.c=.o)))
OBJS := $(OBJS:.S=.o)
vpath %.c . ../common
vpath %.S .

all: $(OUT)/fw.elf

$(OUT)/%.o: %.c | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@

$(OUT)/%.o: %.S | $(OUT)
	$(CC) $(ASFLAGS) -c $< -o $@

$(OUT)/fw.elf: $(OBJS)
	$(LINK)

$(OUT):
	mkdir -p $(OUT)

clean:
	rm -rf $(OUT)/*.o $(OUT)/fw.elf $(OUT)/fw.map

.PHONY: all clean
