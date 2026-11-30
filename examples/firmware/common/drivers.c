#include "drivers.h"

/* ---------------- timer */
void timer_start_periodic(uintptr_t b, uint32_t load)
{
    REG(b, DEMO_TIMER_CTRL_OFFSET) = 0;
    REG(b, DEMO_TIMER_LOAD_OFFSET) = load;
    REG(b, DEMO_TIMER_INTSTAT_OFFSET) = DEMO_TIMER_INTSTAT_IF_Msk;
    REG(b, DEMO_TIMER_CTRL_OFFSET) = DEMO_TIMER_CTRL_EN_Msk | DEMO_TIMER_CTRL_IE_Msk |
                                     DEMO_TIMER_CTRL_PERIODIC_Msk;
}

void timer_ack(uintptr_t b)
{
    REG(b, DEMO_TIMER_INTSTAT_OFFSET) = DEMO_TIMER_INTSTAT_IF_Msk;   /* W1C */
}

/* ---------------- gpio */
void gpio_set(uintptr_t b, uint32_t m) { REG(b, DEMO_GPIO_SET_OFFSET) = m; }
void gpio_clr(uintptr_t b, uint32_t m) { REG(b, DEMO_GPIO_CLR_OFFSET) = m; }
void gpio_toggle(uintptr_t b, uint32_t m)
{
    if (REG(b, DEMO_GPIO_DATAOUT_OFFSET) & m)
        gpio_clr(b, m);
    else
        gpio_set(b, m);
}
uint32_t gpio_in(uintptr_t b) { return REG(b, DEMO_GPIO_DATAIN_OFFSET); }

/* ---------------- i2c */
static int i2c_cmd(uintptr_t b, uint32_t cmd)
{
    REG(b, DEMO_I2C_CMD_OFFSET) = cmd;
    while (!(REG(b, DEMO_I2C_STAT_OFFSET) & DEMO_I2C_STAT_DONE_Msk))
        ;
    REG(b, DEMO_I2C_STAT_OFFSET) = DEMO_I2C_STAT_DONE_Msk;
    return (REG(b, DEMO_I2C_STAT_OFFSET) & DEMO_I2C_STAT_NACK_Msk) ? -1 : 0;
}

int i2c_write(uintptr_t b, uint8_t addr, const uint8_t *d, int n)
{
    int rc = 0;
    REG(b, DEMO_I2C_ADDR_OFFSET) = addr;
    if (i2c_cmd(b, DEMO_I2C_CMD_START_Msk)) {
        rc = -1;
        goto out;
    }
    for (int i = 0; i < n && !rc; i++) {
        REG(b, DEMO_I2C_DATA_OFFSET) = d[i];
        rc = i2c_cmd(b, DEMO_I2C_CMD_WR_Msk);
    }
out:
    i2c_cmd(b, DEMO_I2C_CMD_STOP_Msk);
    return rc;
}

int i2c_write_read(uintptr_t b, uint8_t addr, const uint8_t *w, int nw,
                   uint8_t *r, int nr)
{
    int rc = 0;
    REG(b, DEMO_I2C_ADDR_OFFSET) = addr;
    if (i2c_cmd(b, DEMO_I2C_CMD_START_Msk)) {
        rc = -1;
        goto out;
    }
    for (int i = 0; i < nw && !rc; i++) {
        REG(b, DEMO_I2C_DATA_OFFSET) = w[i];
        rc = i2c_cmd(b, DEMO_I2C_CMD_WR_Msk);
    }
    if (rc || i2c_cmd(b, DEMO_I2C_CMD_START_Msk | DEMO_I2C_CMD_DIR_Msk)) {
        rc = -1;
        goto out;
    }
    for (int i = 0; i < nr; i++) {
        uint32_t c = DEMO_I2C_CMD_RD_Msk | (i == nr - 1 ? DEMO_I2C_CMD_NAK_Msk : 0);
        i2c_cmd(b, c);
        r[i] = REG(b, DEMO_I2C_DATA_OFFSET) & 0xFF;
    }
out:
    i2c_cmd(b, DEMO_I2C_CMD_STOP_Msk);
    return rc;
}

/* ---------------- spi */
void spi_cs(uintptr_t b, int on)
{
    REG(b, DEMO_SPI_CS_OFFSET) = on ? DEMO_SPI_CS_CS0_Msk : 0;
}

uint8_t spi_xfer(uintptr_t b, uint8_t tx)
{
    REG(b, DEMO_SPI_DATA_OFFSET) = tx;
    while (!(REG(b, DEMO_SPI_STAT_OFFSET) & DEMO_SPI_STAT_RXNE_Msk))
        ;
    REG(b, DEMO_SPI_STAT_OFFSET) = DEMO_SPI_STAT_DONE_Msk;
    return REG(b, DEMO_SPI_DATA_OFFSET) & 0xFF;
}

/* ---------------- eMMC (PIO) */
#define MMC_STAT_ALL (DEMO_MMC_STAT_CMD_DONE_Msk | DEMO_MMC_STAT_XFER_DONE_Msk | \
                      DEMO_MMC_STAT_ERR_Msk)

int mmc_cmd(uintptr_t b, uint32_t idx, uint32_t arg, uint32_t *resp)
{
    REG(b, DEMO_MMC_STAT_OFFSET) = MMC_STAT_ALL;
    REG(b, DEMO_MMC_ARG_OFFSET) = arg;
    REG(b, DEMO_MMC_CMD_OFFSET) = (idx << DEMO_MMC_CMD_INDEX_Pos) | DEMO_MMC_CMD_START_Msk;
    uint32_t st;
    do {
        st = REG(b, DEMO_MMC_STAT_OFFSET);
    } while (!(st & (DEMO_MMC_STAT_CMD_DONE_Msk | DEMO_MMC_STAT_ERR_Msk)));
    if (resp) {
        resp[0] = REG(b, DEMO_MMC_RESP0_OFFSET);
        resp[1] = REG(b, DEMO_MMC_RESP1_OFFSET);
        resp[2] = REG(b, DEMO_MMC_RESP2_OFFSET);
        resp[3] = REG(b, DEMO_MMC_RESP3_OFFSET);
    }
    return (st & DEMO_MMC_STAT_ERR_Msk) ? -1 : 0;
}

static int mmc_read_fifo(uintptr_t b, uint32_t *buf, int words)
{
    for (int i = 0; i < words; i++) {
        while (!(REG(b, DEMO_MMC_STAT_OFFSET) & DEMO_MMC_STAT_DATA_RDY_Msk))
            if (REG(b, DEMO_MMC_STAT_OFFSET) & DEMO_MMC_STAT_ERR_Msk)
                return -1;
        buf[i] = REG(b, DEMO_MMC_FIFO_OFFSET);
    }
    return 0;
}

int mmc_init(uintptr_t b, uint32_t *sectors)
{
    uint32_t r[4], ext[128];
    int tries = 0;
    mmc_cmd(b, 0, 0, 0);                                   /* GO_IDLE        */
    do {                                                   /* SEND_OP_COND   */
        if (mmc_cmd(b, 1, 0x40FF8080, r))
            return -1;
    } while (!(r[0] & 0x80000000u) && ++tries < 100);
    if (mmc_cmd(b, 2, 0, r) || mmc_cmd(b, 3, 1u << 16, r) ||   /* CID, RCA=1 */
        mmc_cmd(b, 7, 1u << 16, r))                            /* select     */
        return -1;
    if (mmc_cmd(b, 8, 0, r) || mmc_read_fifo(b, ext, 128))     /* EXT_CSD    */
        return -1;
    *sectors = ext[212 / 4];                                   /* SEC_COUNT  */
    return 0;
}

int mmc_read_block(uintptr_t b, uint32_t blk, uint32_t *buf)
{
    uint32_t r[4];
    if (mmc_cmd(b, 17, blk, r))
        return -1;
    return mmc_read_fifo(b, buf, 128);
}

int mmc_write_block(uintptr_t b, uint32_t blk, const uint32_t *buf)
{
    uint32_t r[4];
    if (mmc_cmd(b, 24, blk, r))
        return -1;
    for (int i = 0; i < 128; i++)
        REG(b, DEMO_MMC_FIFO_OFFSET) = buf[i];
    while (!(REG(b, DEMO_MMC_STAT_OFFSET) &
             (DEMO_MMC_STAT_XFER_DONE_Msk | DEMO_MMC_STAT_ERR_Msk)))
        ;
    return (REG(b, DEMO_MMC_STAT_OFFSET) & DEMO_MMC_STAT_ERR_Msk) ? -1 : 0;
}
