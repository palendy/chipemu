# RS3100 bring-up firmware. Built through `eac build`, which regenerates
# the register header and passes TOOLCHAIN_PATH, CHIP and CHIP_INC (its directory).
CHIP     ?= rs3100
CHIP_INC ?= build/eac
OUT      ?= build
TP       := $(if $(TOOLCHAIN_PATH),$(TOOLCHAIN_PATH)/,)
CC       := $(TP)arm-none-eabi-gcc
SRCS     := startup.c main.c
OBJS     := $(addprefix $(OUT)/,$(SRCS:.c=.o))
CFLAGS   := -mcpu=cortex-m3 -mthumb -O2 -g -ffreestanding -fno-builtin \
            -Wall -Wextra -Werror -I$(CHIP_INC) -include $(CHIP_INC)/$(CHIP)_regs.h $(CFLAGS_EXTRA)

all: $(OUT)/fw.elf

$(OUT)/%.o: %.c $(CHIP_INC)/$(CHIP)_regs.h | $(OUT)
	$(CC) $(CFLAGS) -c $< -o $@

$(OUT)/fw.elf: $(OBJS) link.ld
	$(CC) $(CFLAGS) -nostdlib -nostartfiles -Wl,--build-id=none -T link.ld \
	    -Wl,-Map=$(OUT)/fw.map -o $@ $(OBJS) -lgcc

$(OUT):
	mkdir -p $(OUT)

clean:
	rm -f $(OUT)/*.o $(OUT)/fw.elf $(OUT)/fw.map

.PHONY: all clean
