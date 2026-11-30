/* Drivers for the DEMO_* IP blocks. They use the IP-level macros from the
 * generated <chip>_regs.h, so one driver serves every chip that reuses the IP. */
#ifndef DRIVERS_H
#define DRIVERS_H
#include <stdint.h>

#define REG(base, off) (*(volatile uint32_t *)((uintptr_t)(base) + (off)))

void  timer_start_periodic(uintptr_t base, uint32_t load);
void  timer_ack(uintptr_t base);

void  gpio_set(uintptr_t base, uint32_t mask);
void  gpio_clr(uintptr_t base, uint32_t mask);
void  gpio_toggle(uintptr_t base, uint32_t mask);
uint32_t gpio_in(uintptr_t base);

int   i2c_write(uintptr_t base, uint8_t addr, const uint8_t *d, int n);
int   i2c_write_read(uintptr_t base, uint8_t addr, const uint8_t *w, int nw,
                     uint8_t *r, int nr);

void  spi_cs(uintptr_t base, int on);
uint8_t spi_xfer(uintptr_t base, uint8_t tx);

int   mmc_cmd(uintptr_t base, uint32_t idx, uint32_t arg, uint32_t *resp);
int   mmc_init(uintptr_t base, uint32_t *sectors);
int   mmc_read_block(uintptr_t base, uint32_t blk, uint32_t *buf);
int   mmc_write_block(uintptr_t base, uint32_t blk, const uint32_t *buf);
#endif
