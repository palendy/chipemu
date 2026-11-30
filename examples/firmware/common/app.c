/* chipemu demo firmware: identical for DM4100 (Cortex-M4) and DA5300 (Cortex-A53).
 * Exercises interrupts, GPIO, I2C, SPI and eMMC against devices that the PC
 * provides through the chipemu host bridge, then offers a tiny UART shell. */
#include <stdint.h>
#include "platform.h"
#include "drivers.h"

#define LED_PIN    (1u << 3)
#define BUTTON_PIN (1u << 0)
#define EEPROM_ADDR 0x50

static volatile uint32_t ticks;
static int failures;

/* ------------------------------------------------ tiny console helpers */
static void puts_(const char *s) { while (*s) plat_putc(*s++); }
static void put_hex(uint32_t v, int digits)
{
    for (int i = digits - 1; i >= 0; i--)
        plat_putc("0123456789ABCDEF"[(v >> (i * 4)) & 15]);
}
static void put_dec(uint32_t v)
{
    char b[11];
    int i = 0;
    do { b[i++] = '0' + v % 10; v /= 10; } while (v);
    while (i) plat_putc(b[--i]);
}
static void result(const char *name, int ok)
{
    puts_(ok ? "[PASS] " : "[FAIL] ");
    puts_(name);
    puts_("\r\n");
    if (!ok)
        failures++;
}

/* ------------------------------------------------ interrupt */
void timer0_isr(void)
{
    timer_ack(TIMER0_BASE);
    ticks++;
    gpio_toggle(GPIO0_BASE, LED_PIN);
}

/* ------------------------------------------------ tests */
static void test_timer_irq(void)
{
    timer_start_periodic(TIMER0_BASE, TIMER0_CLOCK_HZ / 100);    /* 10 ms */
    plat_irq_enable(TIMER0_IRQn);
    uint32_t guard = 0;
    while (ticks < 6 && ++guard < 50000000u)
        plat_wfi();
    puts_("  timer ticks="); put_dec(ticks); puts_("\r\n");
    result("timer interrupt + LED toggle", ticks >= 6);
}

static void test_i2c_eeprom(void)
{
    const uint8_t wr[5] = { 0x10, 0xC0, 0xFF, 0xEE, 0x42 };   /* addr, data... */
    const uint8_t at = 0x00;
    uint8_t id[8] = { 0 }, rd[4] = { 0 };
    int ok = i2c_write_read(I2C0_BASE, EEPROM_ADDR, &at, 1, id, 8) == 0;
    puts_("  eeprom[0..7]=\"");
    for (int i = 0; i < 8; i++) plat_putc(id[i] >= 32 && id[i] < 127 ? id[i] : '.');
    puts_("\"\r\n");
    ok = ok && i2c_write(I2C0_BASE, EEPROM_ADDR, wr, 5) == 0;
    ok = ok && i2c_write_read(I2C0_BASE, EEPROM_ADDR, wr, 1, rd, 4) == 0;
    ok = ok && rd[0] == 0xC0 && rd[1] == 0xFF && rd[2] == 0xEE && rd[3] == 0x42;
    result("I2C EEPROM read/write @0x50", ok);
    uint8_t dummy;
    result("I2C NACK from absent device @0x51",
           i2c_write_read(I2C0_BASE, 0x51, &at, 1, &dummy, 1) != 0);
}

static void test_spi_flash(void)
{
    uint8_t id[3], d[8];
    spi_cs(SPI0_BASE, 1);
    spi_xfer(SPI0_BASE, 0x9F);
    for (int i = 0; i < 3; i++) id[i] = spi_xfer(SPI0_BASE, 0);
    spi_cs(SPI0_BASE, 0);
    puts_("  JEDEC id="); put_hex(id[0], 2); put_hex(id[1], 2); put_hex(id[2], 2); puts_("\r\n");
    spi_cs(SPI0_BASE, 1);
    spi_xfer(SPI0_BASE, 0x03);
    spi_xfer(SPI0_BASE, 0); spi_xfer(SPI0_BASE, 0); spi_xfer(SPI0_BASE, 0);
    for (int i = 0; i < 8; i++) d[i] = spi_xfer(SPI0_BASE, 0);
    spi_cs(SPI0_BASE, 0);
    puts_("  flash[0..7]=\"");
    for (int i = 0; i < 8; i++) plat_putc(d[i] >= 32 && d[i] < 127 ? d[i] : '.');
    puts_("\"\r\n");
    result("SPI NOR JEDEC id + read", id[0] == 0xEF && id[1] == 0x40 && id[2] == 0x18);
}

static uint32_t blk[128];

static void test_emmc(void)
{
    uint32_t sectors = 0;
    int ok = mmc_init(MMC0_BASE, &sectors) == 0;
    puts_("  eMMC sectors="); put_dec(sectors); puts_(" ("); put_dec(sectors / 2048); puts_(" MiB)\r\n");
    ok = ok && mmc_read_block(MMC0_BASE, 0, blk) == 0;
    puts_("  block0=\"");
    for (int i = 0; i < 16; i++) {
        char c = (char)(blk[i / 4] >> ((i % 4) * 8));
        plat_putc(c >= 32 && c < 127 ? c : '.');
    }
    puts_("\"\r\n");
    for (int i = 0; i < 128; i++) blk[i] = 0xA5000000u | i;
    ok = ok && mmc_write_block(MMC0_BASE, 2, blk) == 0;
    for (int i = 0; i < 128; i++) blk[i] = 0;
    ok = ok && mmc_read_block(MMC0_BASE, 2, blk) == 0;
    for (int i = 0; i < 128 && ok; i++) ok = blk[i] == (0xA5000000u | i);
    result("eMMC init, read block 0, write+verify block 2", ok);
}

static void test_gpio_input(void)
{
    uint32_t in = gpio_in(GPIO0_BASE);
    puts_("  GPIO in=0x"); put_hex(in, 4); puts_("\r\n");
    result("GPIO input (button on pin 0 pressed)", (in & BUTTON_PIN) != 0);
}

/* ------------------------------------------------ shell */
static void shell(void)
{
    char line[32];
    int n = 0;
    puts_("> ");
    for (;;) {
        int c = plat_getc();
        if (c < 0) continue;
        if (c == '\r' || c == '\n') {
            line[n] = 0;
            puts_("\r\n");
            if (n == 0) {
            } else if (line[0] == 'i' && line[1] == 'd') {
                puts_("chipid=0x"); put_hex(SYSCTRL_CHIPID, 8); puts_("\r\n");
            } else if (line[0] == 't') {
                puts_("ticks="); put_dec(ticks); puts_("\r\n");
            } else if (line[0] == 'l') {
                gpio_toggle(GPIO0_BASE, LED_PIN); puts_("led toggled\r\n");
            } else {
                puts_("commands: id, ticks, led\r\n");
            }
            n = 0;
            puts_("> ");
        } else if (n < (int)sizeof(line) - 1) {
            line[n++] = (char)c;
            plat_putc((char)c);
        }
    }
}

int main(void)
{
    plat_init();
    puts_("\r\n== chipemu demo firmware on " CHIP_NAME " (" CHIP_CORE ") ==\r\n");
    puts_("chipid=0x"); put_hex(SYSCTRL_CHIPID, 8);
    puts_(" bootmode="); put_dec(SYSCTRL_BOOTMODE); puts_("\r\n");
    SYSCTRL_CLKEN = 0x3F;

    test_timer_irq();
    test_gpio_input();
    test_i2c_eeprom();
    test_spi_flash();
    test_emmc();

    if (failures) {
        puts_("TESTS FAILED: "); put_dec(failures); puts_("\r\n");
    } else {
        puts_("ALL TESTS PASSED\r\n");
    }
    shell();
    return 0;
}
