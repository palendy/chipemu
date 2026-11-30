/* NX2200 bring-up firmware for the NX2200-EVK.
 * Register names come from the generated nx2200_regs.h (chip.yaml is the source).
 * Section numbers refer to docs/NX2200-datasheet.md rev 0.7.
 *
 * Steps, in bring-up order:
 *   1. UART0 console: banner with SYSCON.CHIPID
 *   2. TICK interrupt (IRQn 11) blinks LED1 (PORT0 pin 5)
 *   3. TWI0: read WHO_AM_I (reg 0x0F) of the temperature sensor at 0x48
 */
#include <stdint.h>

#define NVIC_ISER0 (*(volatile uint32_t *)0xE000E100u)

#define LED1_PIN     5u       /* section 9: LED1 on PORT0 pin 5, active high */
#define TEMP_ADDR    0x48u    /* section 9: temperature sensor 7-bit address */
#define TEMP_WHOAMI  0x0Fu    /* section 9: WHO_AM_I register, reads 0xA1    */
#define BAUDRATE     115200u
#define TICK_HZ      10u      /* LED1 toggles every 100 ms */

/* ---- clocks (section 4): PCLK = HCLK / (PCLKDIV + 1) ---- */
static uint32_t pclk_hz(void)
{
    return CHIP_CPU_CLOCK_HZ / (SYSCON_PCLKDIV + 1u);
}

/* ---- UART0 console (section 5) ---- */
static void uart_init(void)
{
    UART0_BAUD = (pclk_hz() / BAUDRATE) & UART0_BAUD_DIV_Msk;   /* divider = PCLK / baud */
    UART0_CTRL = UART0_CTRL_EN_Msk;
}

static void uart_putc(char c)
{
    while (UART0_STAT & UART0_STAT_TXBUSY_Msk)   /* write TXD only when TXBUSY = 0 */
        ;
    UART0_TXD = (uint8_t)c;
}

static void uart_puts(const char *s)
{
    while (*s) {
        if (*s == '\n')
            uart_putc('\r');
        uart_putc(*s++);
    }
}

static void uart_hex(uint32_t v, int digits)
{
    for (int i = digits - 1; i >= 0; i--)
        uart_putc("0123456789ABCDEF"[(v >> (4 * i)) & 0xF]);
}

static void uart_dec(uint32_t v)
{
    char b[10];
    int n = 0;
    do {
        b[n++] = (char)('0' + v % 10u);
        v /= 10u;
    } while (v);
    while (n)
        uart_putc(b[--n]);
}

/* ---- TICK (section 6) + LED1 (sections 7, 9) ---- */
static volatile uint32_t ticks;

void TICK_IRQHandler(void)
{
    TICK_FLAG = TICK_FLAG_TF_Msk;            /* TF: write 1 to clear */
    ticks++;
    if (ticks & 1u)
        PORT0_DSET = 1u << LED1_PIN;
    else
        PORT0_DCLR = 1u << LED1_PIN;
}

static void tick_start(void)
{
    PORT0_DCLR = 1u << LED1_PIN;
    PORT0_DIR |= 1u << LED1_PIN;             /* 1 = output */
    TICK_LOAD = pclk_hz() / TICK_HZ;         /* counts down at the PCLK rate */
    TICK_FLAG = TICK_FLAG_TF_Msk;
#ifdef ONESHOT_TEST
    TICK_CTRL = TICK_CTRL_RUN_Msk | TICK_CTRL_IE_Msk | TICK_CTRL_ONESHOT_Msk;
#else
    TICK_CTRL = TICK_CTRL_RUN_Msk | TICK_CTRL_IE_Msk;   /* periodic: ONESHOT = 0 */
#endif
    NVIC_ISER0 = 1u << TICK_IRQn;
    __asm volatile("cpsie i" ::: "memory");
}

/* ---- TWI0 master (section 8): one command per CMD write, wait for DONE ---- */
static int twi_cmd(uint32_t cmd)
{
    uint32_t st;
    uint32_t guard = 1000000u;

    TWI0_STAT = TWI0_STAT_DONE_Msk;          /* DONE: write 1 to clear */
    TWI0_CMD = cmd;
    while (!((st = TWI0_STAT) & TWI0_STAT_DONE_Msk))
        if (--guard == 0u)
            return -2;                       /* command never finished */
    return (st & TWI0_STAT_NACK_Msk) ? -1 : 0;
}

/* returns 0 and the byte in *val, -1 on NACK, -2 on timeout */
static int twi_read_reg(uint8_t addr7, uint8_t reg, uint8_t *val)
{
    int r;

    TWI0_ADDR = addr7;                       /* RD = 0: write transfer */
    r = twi_cmd(TWI0_CMD_START_Msk);
    if (r == 0) {
        TWI0_DATA = reg;
        r = twi_cmd(TWI0_CMD_WR_Msk);
    }
    if (r == 0) {
        TWI0_ADDR = addr7 | TWI0_ADDR_RD_Msk;    /* repeated START, read transfer */
        r = twi_cmd(TWI0_CMD_START_Msk);
    }
    if (r == 0) {
        r = twi_cmd(TWI0_CMD_RD_Msk);
        if (r == -1)
            r = 0;                           /* NACK describes sent bytes; not checked after RD */
        *val = (uint8_t)(TWI0_DATA & TWI0_DATA_DATA_Msk);
    }
    (void)twi_cmd(TWI0_CMD_STOP_Msk);        /* always release the bus */
    return r;
}

int main(void)
{
    uint8_t id = 0;
    uint32_t seen = 0;
    int r;

    /* 1. console */
    uart_init();
    uart_puts("\nNX2200 bring-up\n");
    uart_puts("CHIPID=0x");
    uart_hex(SYSCON_CHIPID, 8);
    uart_puts("\n");

    /* 2. TICK interrupt blinks LED1 */
    tick_start();
    uart_puts("TICK started\n");

    /* 3. temperature sensor WHO_AM_I over TWI0 */
    r = twi_read_reg(TEMP_ADDR, TEMP_WHOAMI, &id);
    if (r == 0) {
        uart_puts("TEMP WHO_AM_I=0x");
        uart_hex(id, 2);
        uart_puts(id == 0xA1u ? " OK\n" : " UNEXPECTED\n");
    } else {
        uart_puts(r == -1 ? "TEMP NACK\n" : "TEMP TIMEOUT\n");
    }

    for (;;) {
        uint32_t t = ticks;                  /* only the ISR increments ticks */
        if (t != seen) {
            seen = t;
            if (t <= 10u) {
                uart_puts("tick=");
                uart_dec(t);
                uart_puts((t & 1u) ? " LED1=1\n" : " LED1=0\n");
            }
        }
        __asm volatile("wfi");
    }
}
