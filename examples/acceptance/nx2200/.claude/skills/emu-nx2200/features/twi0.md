# TWI0 (0x5000_4000, IRQn 12, DS §8, board DS §9)

- **What:** byte-level I2C master. ADDR ([6:0] address, bit7 RD), DATA, CMD (START, STOP, WR, RD), STAT (DONE w1c, NACK, BUSY), IE (DONEIE).
- **Model:** `i2c`, `ip/nx_twi.yaml`. Each CMD bit is one bus operation forwarded to the board device. No device at the address: START sets NACK, RD returns 0xFF.
- **Board device:** `EvkTempSensor` at 0x48 in `devices.py`. WHO_AM_I 0x0F = 0xA1; temperature 0x00/0x01 MSB first, 1/256 degC (`set_temperature`). Fault hook `nack_writes`. `sensor.log` records the bus sequence.
- **Firmware use:** `twi_read_reg()` in `main.c`: ADDR=0x48, START, DATA=0x0F, WR, ADDR=0x48|0x80, START, RD, STOP; one CMD bit per write, DONE cleared and polled each time.
- **Proof:** `tests/test_3_twi.py`: console `TEMP WHO_AM_I=0xA1 OK` and bus log `start W, write 0x0F, start R, read 0xA1, stop`; a changed ID shows as `0x5C UNEXPECTED`; an empty bus shows `TEMP NACK`.
- **Gotchas:** BUSY always 0 and DONE immediate. Combined CMD bits run START, WR, RD, STOP here; the datasheet does not define them. Master ACK/NACK after RD is not modelled. The interrupt (DONEIE) is modelled but not exercised.
