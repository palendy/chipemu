# Build ST's STM32F4-Discovery examples, unmodified, for the emulated STM32F407.
#   make                 all examples -> build/<Example>.elf
#   make EXAMPLES=TIM/TIM_TimeBase
# Sources come from vendor/ (python3 fetch_vendor.py). GCC only: the startup
# file and linker script are ST's GCC/STM32CubeIDE versions.
V        := vendor
EXAMPLES ?= TIM/TIM_TimeBase GPIO/GPIO_EXTI UART/UART_TwoBoards_ComPolling \
            UART/UART_TwoBoards_ComIT I2C/I2C_TwoBoards_ComPolling I2C/I2C_TwoBoards_ComIT \
            SPI/SPI_FullDuplex_ComPolling SPI/SPI_FullDuplex_ComIT
CROSS    ?= arm-none-eabi-
CC        = $(TOOLCHAIN_PATH)$(CROSS)gcc
OUT      ?= build

# what STM32CubeIDE generates for this part (Cortex-M4F, hard float)
CPUFLAGS  = -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard
CFLAGS    = $(CPUFLAGS) -Os -g3 -std=gnu11 -ffunction-sections -fdata-sections -Wall \
            -DSTM32F407xx -DUSE_HAL_DRIVER \
            -I$(V)/bsp -I$(V)/hal/Inc -I$(V)/device -I$(V)/cmsis
LDFLAGS   = $(CPUFLAGS) --specs=nano.specs --specs=nosys.specs -Wl,--gc-sections -static

HAL_SRC   = $(wildcard $(V)/hal/Src/*.c)
COMMON    = $(HAL_SRC) $(V)/bsp/stm32f4_discovery.c $(V)/device/startup_stm32f407xx.s

name      = $(notdir $(1))
ELFS      = $(foreach e,$(EXAMPLES),$(OUT)/$(call name,$(e)).elf)

all: $(V)/hal/Src/stm32f4xx_hal.c $(ELFS)
	@cp $(OUT)/TIM_TimeBase.elf $(OUT)/fw.elf 2>/dev/null || true

$(V)/hal/Src/stm32f4xx_hal.c:
	python3 fetch_vendor.py

define example
$(OUT)/$(call name,$(1)).elf: $(wildcard $(V)/examples/$(1)/Src/*.c) $(COMMON)
	@mkdir -p $(OUT)
	@echo "  LINK  $$@"
	@$(CC) $(CFLAGS) -I$(V)/examples/$(1)/Inc $$^ $(LDFLAGS) -Wl,--no-warn-rwx-segments \
	  -T $(V)/examples/$(1)/STM32CubeIDE/STM32F407VGTX_FLASH.ld \
	  -Wl,-Map=$(OUT)/$(call name,$(1)).map -o $$@ 2>&1 | grep -v "is not implemented and will always fail\|in function .*_r.:$$$$" || true
	@$(CROSS)size $$@ | tail -1
endef
$(foreach e,$(EXAMPLES),$(eval $(call example,$(e))))

clean:
	rm -rf $(OUT)
.PHONY: all clean
