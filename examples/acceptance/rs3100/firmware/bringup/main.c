/* RS3100 bring-up firmware for the RS3100-EVK (board/EVK.md rev B).
 *
 * Order: clocks, console banner with CHIPID, I2C EEPROM write/read-back,
 * I2C probe of the empty address 0x51, SPI NOR JEDEC ID, then TIMER0
 * interrupts blinking LED D1.
 *
 * Every register name comes from the generated rs3100_regs.h. The rules this
 * code follows are RTL facts (file:line) that the emulator does not all
 * enforce; `eac cosim` replays the run into the RTL to check them:
 *  - A block answers only while its SYSCTRL.CLKRDY bit is 1, 16 clocks after
 *    CLKEN (rs3100_sysctrl.v:80-87, rs3100_periph.v:65-70): poll CLKRDY.
 *  - All accesses are 32-bit. 8-bit IP registers sit on bits [7:0] at a
 *    4-byte stride (rs3100_periph.v:11-13). A GPIO0 access at an unaligned
 *    address hangs the bus (gpio_top.v:344-346,373-374).
 *  - UART: poll LSR.THRE before each byte (16-byte FIFO, uart_regs.v:593).
 *  - I2C: poll SR.TIP after each byte command, read SR.RXACK before STO
 *    (a STOP clears RXACK: i2c_master_bit_ctrl.v:720), wait for SR.BUSY = 0
 *    after STO.
 *  - SPI: one byte at a time, wait for SPSR.RFEMPTY = 0, then read SPDR.
 *    Chip select is GPIO0[8] (board/EVK.md SPI0).
 */
#include <stdint.h>

/* ---- board (board/EVK.md) ---- */
#define LED_D1          (1u << 0)     /* GPIO0[0], high = on */
#define LED_ALL         (0xFu << 0)   /* GPIO0[3:0] D1..D4 */
#define FLASH_CS        (1u << 8)     /* GPIO0[8], low = selected */
#define EEPROM_ADDR     0x50u         /* U7 24LC256 */
#define EMPTY_ADDR      0x51u         /* U8 footprint, not populated */
#define EEPROM_OFFSET   0x0100u       /* test location inside one 64-byte page */

/* ---- settings derived from the 50 MHz clock (rtl/rs3100_top.v:3-4) ---- */
#define UART_DIVISOR    27u           /* 50e6 / (16 * 27) = 115741 baud (uart_regs.v:690-707) */
#define I2C_PRESCALE    99u           /* SCL = clk / (5 * (PRER + 1)) = 100 kHz (i2c_master_bit_ctrl.v:216-232,547-572) */
#define SPI_SPR         2u            /* SCK = clk / 8 = 6.25 MHz (simple_spi_top.v:238) */
#define TICK_PRESC      49u           /* 50 MHz / 50 = 1 MHz count clock (rs3100_timer.v:39) */
#define TICK_LOAD       (20000u - 1u) /* 20000 counts = 20 ms per interrupt (rs3100_timer.v:41-43) */
#define TICKS_PRINTED   8u

#define NVIC_ISER0      (*(volatile uint32_t *)0xE000E100u)

#define I2C_CMD_TIMEOUT 200000u       /* register polls; one byte is about 4500 clocks at 100 kHz */
#define EEPROM_POLLS    2000u         /* address polls; each takes > 90 us at 100 kHz, write cycle <= 5 ms */

static volatile uint32_t ticks;
static volatile uint32_t led_d1;

/* ------------------------------------------------------------ clocks */
static int clk_enable(uint32_t mask)
{
    SYSCTRL_CLKEN = SYSCTRL_CLKEN | mask;
    for (uint32_t n = 0; n < 1000u; n++) {
        if ((SYSCTRL_CLKRDY & mask) == mask) {
            return 0;
        }
    }
    return -1;
}

/* ------------------------------------------------------------ console */
static void uart_init(void)
{
    UART0_LCR = UART0_LCR_DLAB_Msk;
    UART0_DLL = UART_DIVISOR & 0xFFu;
    UART0_DLM = UART_DIVISOR >> 8;
    UART0_LCR = 0x03u;                /* 8 data bits, no parity, 1 stop bit */
    UART0_IER = 0u;
}

static void putch(char c)
{
    while (!(UART0_LSR & UART0_LSR_THRE_Msk)) {
    }
    UART0_THR = (uint8_t)c;
}

static void puts_(const char *s)
{
    while (*s) {
        putch(*s++);
    }
}

static void puthex(uint32_t v, int digits)
{
    for (int i = digits - 1; i >= 0; i--) {
        putch("0123456789ABCDEF"[(v >> (4 * i)) & 0xFu]);
    }
}

static void putdec(uint32_t v)
{
    char b[10];
    int n = 0;
    do {
        b[n++] = (char)('0' + v % 10u);
        v /= 10u;
    } while (v);
    while (n) {
        putch(b[--n]);
    }
}

/* ------------------------------------------------------------ I2C0 */
enum { I2C_OK = 0, I2C_NACK = 1, I2C_TIMEOUT = 2 };

static void i2c_init(void)
{
    I2C0_CTR = 0u;                    /* disable while the prescaler changes */
    I2C0_PRERLO = I2C_PRESCALE & 0xFFu;
    I2C0_PRERHI = I2C_PRESCALE >> 8;
    I2C0_CTR = I2C0_CTR_EN_Msk;
}

/* Send one byte (with START when sta is set). Returns I2C_OK when acknowledged. */
static int i2c_write_byte(uint8_t b, uint32_t sta)
{
    I2C0_TXR = b;
    I2C0_CR = I2C0_CR_WR_Msk | sta;
    for (uint32_t n = 0; n < I2C_CMD_TIMEOUT; n++) {
        uint32_t sr = I2C0_SR;
        if (!(sr & I2C0_SR_TIP_Msk)) {
            return (sr & I2C0_SR_RXACK_Msk) ? I2C_NACK : I2C_OK;
        }
    }
    return I2C_TIMEOUT;
}

/* Receive one byte; nack = 1 on the last byte of a read. */
static int i2c_read_byte(uint8_t *b, int nack)
{
    I2C0_CR = I2C0_CR_RD_Msk | (nack ? I2C0_CR_ACK_Msk : 0u);
    for (uint32_t n = 0; n < I2C_CMD_TIMEOUT; n++) {
        if (!(I2C0_SR & I2C0_SR_TIP_Msk)) {
            *b = (uint8_t)I2C0_RXR;
            return I2C_OK;
        }
    }
    return I2C_TIMEOUT;
}

static int i2c_stop(void)
{
    I2C0_CR = I2C0_CR_STO_Msk;
    for (uint32_t n = 0; n < I2C_CMD_TIMEOUT; n++) {
        if (!(I2C0_SR & I2C0_SR_BUSY_Msk)) {
            return I2C_OK;
        }
    }
    return I2C_TIMEOUT;
}

/* Address a target for writing and release the bus. I2C_OK = it answered. */
static int i2c_probe(uint8_t addr7)
{
    int r = i2c_write_byte((uint8_t)(addr7 << 1), I2C0_CR_STA_Msk);
    int s = i2c_stop();
    return r != I2C_OK ? r : s;
}

static int eeprom_set_pointer(uint16_t off)
{
    int r = i2c_write_byte((uint8_t)(EEPROM_ADDR << 1), I2C0_CR_STA_Msk);
    if (r == I2C_OK) r = i2c_write_byte((uint8_t)(off >> 8), 0u);
    if (r == I2C_OK) r = i2c_write_byte((uint8_t)off, 0u);
    return r;
}

static int eeprom_write(uint16_t off, const uint8_t *d, uint32_t len)
{
    int r = eeprom_set_pointer(off);
    for (uint32_t i = 0; r == I2C_OK && i < len; i++) {
        r = i2c_write_byte(d[i], 0u);
    }
    int s = i2c_stop();               /* the write cycle starts at the STOP */
    if (r != I2C_OK) {
        return r;
    }
    if (s != I2C_OK) {
        return s;
    }
    /* 24LC256 does not acknowledge its address during the write cycle (<= 5 ms) */
    for (uint32_t n = 0; n < EEPROM_POLLS; n++) {
        r = i2c_probe(EEPROM_ADDR);
        if (r != I2C_NACK) {
            return r;
        }
    }
    return I2C_TIMEOUT;
}

static int eeprom_read(uint16_t off, uint8_t *d, uint32_t len)
{
    int r = eeprom_set_pointer(off);
    if (r == I2C_OK) {
        r = i2c_write_byte((uint8_t)((EEPROM_ADDR << 1) | 1u), I2C0_CR_STA_Msk);
    }
    for (uint32_t i = 0; r == I2C_OK && i < len; i++) {
        r = i2c_read_byte(&d[i], i == len - 1u);
    }
    int s = i2c_stop();
    return r != I2C_OK ? r : s;
}

static const char *i2c_err(int r)
{
    return r == I2C_NACK ? "NACK" : r == I2C_TIMEOUT ? "TIMEOUT" : "OK";
}

/* ------------------------------------------------------------ SPI0 + GPIO0 */
static void gpio_init(void)
{
    GPIO0_OUT = FLASH_CS;             /* LEDs off, CS# high, before the pads are driven */
    GPIO0_OE = LED_ALL | FLASH_CS;
}

static void spi_init(void)
{
    SPI0_SPER = 0u;                   /* SPIF after every byte, SPRE = 0 */
    SPI0_SPCR = SPI0_SPCR_SPE_Msk | SPI_SPR;   /* mode 0: CPOL = 0, CPHA = 0 */
}

static int spi_xfer(uint8_t tx, uint8_t *rx)
{
    SPI0_SPDR = tx;
    for (uint32_t n = 0; n < 100000u; n++) {
        if (!(SPI0_SPSR & SPI0_SPSR_RFEMPTY_Msk)) {
            *rx = (uint8_t)SPI0_SPDR;
            SPI0_SPSR = SPI0_SPSR_SPIF_Msk;    /* write 1 to clear */
            return 0;
        }
    }
    return -1;
}

/* Only called before the TIMER0 interrupt is enabled: the handler also writes GPIO0_OUT. */
static void flash_select(int on)
{
    uint32_t o = GPIO0_OUT;
    GPIO0_OUT = on ? (o & ~FLASH_CS) : (o | FLASH_CS);
}

static int flash_jedec_id(uint8_t id[3])
{
    uint8_t dummy;
    int r;
    flash_select(1);
    r = spi_xfer(0x9Fu, &dummy);
    for (int i = 0; r == 0 && i < 3; i++) {
        r = spi_xfer(0x00u, &id[i]);
    }
    flash_select(0);
    return r;
}

/* ------------------------------------------------------------ TIMER0 */
void TIMER0_IRQHandler(void)
{
    uint32_t o;
    TIMER0_INTCLR = 1u;               /* any write clears RIS (rs3100_timer.v:66) */
    o = GPIO0_OUT ^ LED_D1;
    GPIO0_OUT = o;
    led_d1 = o & LED_D1;
    ticks++;
}

static void timer_start(void)
{
    TIMER0_LOAD = TICK_LOAD;
    TIMER0_CTRL = (TICK_PRESC << TIMER0_CTRL_PRESC_Pos) | TIMER0_CTRL_PERIODIC_Msk |
                  TIMER0_CTRL_IE_Msk | TIMER0_CTRL_EN_Msk;
    NVIC_ISER0 = 1u << TIMER0_IRQn;
}

/* ------------------------------------------------------------ main */
int main(void)
{
    static const uint8_t pattern[4] = { 0xA5u, 0x5Au, 0xC3u, 0x3Cu };
    uint8_t rd[4] = { 0, 0, 0, 0 };
    uint8_t id[3] = { 0, 0, 0 };
    uint32_t seen = 0, printed = 0;
    int clk, r;

    clk = clk_enable(SYSCTRL_CLKEN_UART0_Msk | SYSCTRL_CLKEN_I2C0_Msk |
                     SYSCTRL_CLKEN_SPI0_Msk | SYSCTRL_CLKEN_GPIO0_Msk);
    /* Without a console clock there is nothing to report with: try anyway. */
    uart_init();
    puts_("RS3100 bring-up CHIPID=0x");
    puthex(SYSCTRL_CHIPID, 8);
    puts_(clk == 0 ? "\r\n" : " CLKRDY TIMEOUT\r\n");

    gpio_init();
    i2c_init();
    spi_init();

    /* I2C0: write 4 bytes to the EEPROM and read them back */
    r = eeprom_write(EEPROM_OFFSET, pattern, 4u);
    if (r == I2C_OK) {
        r = eeprom_read(EEPROM_OFFSET, rd, 4u);
    }
    puts_("EEPROM ");
    if (r != I2C_OK) {
        puts_(i2c_err(r));
    } else {
        int same = 1;
        for (int i = 0; i < 4; i++) {
            puthex(rd[i], 2);
            same &= rd[i] == pattern[i];
        }
        puts_(same ? " OK" : " MISMATCH");
    }
    puts_("\r\n");

    /* I2C0: nothing is fitted at 0x51, so the address must not be acknowledged */
    r = i2c_probe(EMPTY_ADDR);
    puts_("I2C 0x51 ");
    puts_(r == I2C_OK ? "ACK" : i2c_err(r));
    puts_("\r\n");

    /* SPI0: JEDEC ID of the NOR flash (EF 40 18 on the EVK) */
    r = flash_jedec_id(id);
    puts_("JEDEC ");
    if (r != 0) {
        puts_("TIMEOUT");
    } else {
        puthex(id[0], 2);
        puthex(id[1], 2);
        puthex(id[2], 2);
        puts_(id[0] == 0xEFu && id[1] == 0x40u && id[2] == 0x18u ? " OK" : " UNEXPECTED");
    }
    puts_("\r\n");

    /* TIMER0: one interrupt every 20 ms toggles LED D1 */
    puts_("TIMER0 20ms\r\n");
    timer_start();
    for (;;) {
        uint32_t t, led;
        /* Snapshot with interrupts masked; WFI still wakes on a pending interrupt. */
        __asm volatile("cpsid i");
        t = ticks;
        led = led_d1;
        if (t == seen) {
            __asm volatile("wfi");
        }
        __asm volatile("cpsie i");
        if (t != seen) {
            seen = t;
            if (printed < TICKS_PRINTED) {
                printed++;
                puts_("tick=");
                putdec(t);
                puts_(" D1=");
                putch(led ? '1' : '0');
                puts_("\r\n");
            }
        }
    }
}
