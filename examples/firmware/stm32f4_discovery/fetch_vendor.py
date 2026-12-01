#!/usr/bin/env python3
"""Download ST's public STM32F4-Discovery sources at pinned versions.

Nothing here is written by eac: the examples, HAL, CMSIS headers,
startup file, linker scripts and the SVD all come from ST / Arm repositories
and are used unmodified. They are fetched (not committed) so their own
licences stay with them.

    python3 fetch_vendor.py            # -> vendor/
"""
import os
import re
import sys
import time
import urllib.error
import urllib.request

RAW = "https://raw.githubusercontent.com"
CUBE = f"{RAW}/STMicroelectronics/STM32CubeF4/v1.28.1"
HAL = f"{RAW}/STMicroelectronics/stm32f4xx_hal_driver/v1.8.3"
DEV = f"{RAW}/STMicroelectronics/cmsis_device_f4/v2.6.10"
BSP = f"{RAW}/STMicroelectronics/stm32f4discovery-bsp/v2.1.6"
SVD = f"{RAW}/cmsis-svd/cmsis-svd-data/main/data/STMicro/STM32F407.svd"

EXAMPLES = [
    "TIM/TIM_TimeBase",
    "GPIO/GPIO_EXTI",
    "UART/UART_TwoBoards_ComPolling",
    "UART/UART_TwoBoards_ComIT",
    "I2C/I2C_TwoBoards_ComPolling",
    "I2C/I2C_TwoBoards_ComIT",
    "SPI/SPI_FullDuplex_ComPolling",
    "SPI/SPI_FullDuplex_ComIT",
]
EXAMPLE_FILES = ["Src/main.c", "Src/stm32f4xx_it.c", "Src/stm32f4xx_hal_msp.c",
                 "Src/system_stm32f4xx.c", "Inc/main.h", "Inc/stm32f4xx_hal_conf.h",
                 "Inc/stm32f4xx_it.h", "STM32CubeIDE/STM32F407VGTX_FLASH.ld",
                 "readme.txt"]
CMSIS = ["core_cm4.h", "cmsis_gcc.h", "cmsis_compiler.h", "cmsis_version.h",
         "mpu_armv7.h", "cmsis_armclang.h", "cmsis_armcc.h"]

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "vendor")
CHIP_VENDOR = os.path.join(HERE, "..", "..", "chips", "stm32f407", "vendor")


def get(url, dest, optional=False):
    if os.path.exists(dest):
        return True
    for attempt in range(5):   # GitHub raw answers 5xx now and then
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read()
            break
        except urllib.error.HTTPError as e:
            if optional and e.code == 404:
                return False
            if e.code < 500 or attempt == 4:
                sys.exit(f"fetch failed: {url}: {e}")
        except urllib.error.URLError as e:
            if attempt == 4:
                sys.exit(f"fetch failed: {url}: {e}")
        time.sleep(2 ** attempt)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)
    return True


def main():
    get(SVD, f"{CHIP_VENDOR}/STM32F407.svd")
    for e in EXAMPLES:
        for f in EXAMPLE_FILES:
            get(f"{CUBE}/Projects/STM32F4-Discovery/Examples/{e}/{f}",
                f"{OUT}/examples/{e}/{f}", optional=f.endswith((".ld", "_msp.c")))
    for h in CMSIS:
        get(f"{CUBE}/Drivers/CMSIS/Include/{h}", f"{OUT}/cmsis/{h}")
    for f in ["Include/stm32f4xx.h", "Include/stm32f407xx.h",
              "Include/system_stm32f4xx.h", "Source/Templates/gcc/startup_stm32f407xx.s",
              "LICENSE.md"]:
        get(f"{DEV}/{f}", f"{OUT}/device/{os.path.basename(f)}")
    for f in ["stm32f4_discovery.c", "stm32f4_discovery.h"]:
        get(f"{BSP}/{f}", f"{OUT}/bsp/{f}")
    get(f"{HAL}/LICENSE.md", f"{OUT}/hal/LICENSE.md")

    # HAL: every module any example enables, plus the headers they pull in
    mods = set()
    for e in EXAMPLES:
        conf = open(f"{OUT}/examples/{e}/Inc/stm32f4xx_hal_conf.h").read()
        mods |= set(re.findall(r"^#define HAL_(\w+)_MODULE_ENABLED", conf, re.M))
    srcs = ["stm32f4xx_hal.c"]
    for m in sorted(mods):
        if m == "MODULE":
            continue
        srcs += [f"stm32f4xx_hal_{m.lower()}.c", f"stm32f4xx_hal_{m.lower()}_ex.c"]
    todo = []
    for s in srcs:
        if get(f"{HAL}/Src/{s}", f"{OUT}/hal/Src/{s}", optional=True):
            todo.append(f"{OUT}/hal/Src/{s}")
    todo += [f"{OUT}/examples/{e}/Inc/stm32f4xx_hal_conf.h" for e in EXAMPLES]
    todo.append(f"{OUT}/bsp/stm32f4_discovery.h")
    seen = set()
    while todo:
        path = todo.pop()
        for inc in re.findall(r'#\s*include\s+"([^"]+)"', open(path, errors="replace").read()):
            if not inc.startswith("stm32f4xx_") and not inc.startswith("Legacy/"):
                continue
            if inc in seen or inc in ("stm32f4xx_hal_conf.h", "stm32f4xx_it.h"):
                continue
            seen.add(inc)
            dest = f"{OUT}/hal/Inc/{inc}"
            if get(f"{HAL}/Inc/{inc}", dest, optional=True):
                todo.append(dest)
    print(f"vendor sources in {OUT}: {len(EXAMPLES)} examples, "
          f"{len([s for s in os.listdir(OUT + '/hal/Src')])} HAL sources")


if __name__ == "__main__":
    main()
