"""Behaviour models and the register "roles" each one understands.

A role binds a part of the behaviour (e.g. "the byte written here is sent
out of the UART") to a register or field in the chip's own register map.
Keep ROLES in the same order as CERole in runtime/qemu/eac.h.
"""

ROLES = [
    # uart
    "tx_data", "rx_data", "tx_ready", "rx_valid", "rx_irq_en", "tx_irq_en",
    # timer
    "load", "count", "enable", "irq_en", "irq_flag", "periodic",
    # gpio
    "out", "in", "dir", "set", "clr",
    # i2c / spi
    "addr", "start", "stop", "write", "read", "read_dir",
    "nack", "done", "busy", "cs",
    # mmc
    "arg", "cmd_index", "cmd_trigger", "resp0", "resp1",
    "resp2", "resp3", "data", "error", "data_ready",
    "xfer_done", "cmd_done",
    # timer (v0.3): counter clock = clock_hz / (prescale + 1)
    "prescale",
    # i2c (v0.4): bus busy, set by START and cleared by STOP (e.g. OpenCores SR.BUSY)
    "bus_busy",
    # i2c (v0.4): the bit that makes the master NACK the byte it reads (OpenCores CR.ACK)
    "send_nack",
]

# model -> (required roles, recommended roles, short description)
MODELS = {
    "generic": ((), (), "plain registers: reset values, RO/RW/W1C, no side effects"),
    "uart": (("tx_data",), ("rx_data", "tx_ready", "rx_valid", "rx_irq_en"),
             "byte UART; TX goes to the PC console, PC keystrokes arrive on RX"),
    "timer": (("load", "irq_flag"), ("enable", "count", "irq_en", "periodic", "prescale"),
              "down-counter from LOAD at clock_hz, sets irq_flag at zero"),
    "gpio": (("out",), ("in", "set", "clr", "dir"),
             "output changes are shown and sent to the host; inputs read from the host"),
    "i2c": (("addr", "tx_data", "rx_data", "start", "stop", "write", "read"),
            ("read_dir", "nack", "done", "irq_en", "bus_busy", "send_nack", "enable"),
            "byte-level I2C master; slaves are Python objects on the PC"),
    "spi": (("tx_data", "rx_data"), ("cs", "rx_valid", "done", "irq_en"),
            "byte SPI master; writing tx_data clocks one byte to the host device"),
    "mmc": (("arg", "cmd_index", "resp0", "data"),
            ("cmd_trigger", "cmd_done", "xfer_done", "data_ready", "error",
             "resp1", "resp2", "resp3", "irq_en"),
            "PIO eMMC/SD host; the card is a Python object backed by an image file"),
    "host": ((), (), "every register access is answered by a Python model on the PC "
             "(vendor IP whose behaviour roles cannot express)"),
    # Built-in model of a standard IP; registers are generated, no roles needed.
    "ns16550": ((), (), "16550-compatible UART (8250/16550A, DesignWare APB UART, OpenCores "
                "uart16550): RBR/THR/IER/IIR/FCR/LCR/MCR/LSR/MSR/SCR, DLL/DLM behind "
                "LCR.DLAB, 16-byte FIFOs, IIR priorities; reg_shift 0 or 2"),
    # Standard IP with an existing emulator model: no register map needed.
    "pl011": ((), (), "Arm PrimeCell PL011 UART (existing QEMU/Renode model)"),
}

KNOWN_IP_MODELS = {"pl011"}
UART_MODELS = {"uart", "pl011", "ns16550"}

# trigger-style roles: writing 1 performs an action; the bit never sticks
TRIGGER_ROLES = {"start", "stop", "write", "read", "cmd_trigger", "set", "clr"}

# one-bit flag/enable roles that may be bound inverted ("!REG.FIELD"): the role
# is true when the bit is 0, e.g. periodic: "!CTRL.ONESHOT", tx_ready: "!STAT.TXBUSY"
INVERTIBLE_ROLES = {"tx_ready", "rx_valid", "rx_irq_en", "tx_irq_en", "enable", "irq_en",
                    "periodic", "read_dir", "nack", "done", "busy", "bus_busy", "send_nack", "error",
                    "data_ready", "xfer_done", "cmd_done"}

CORES_M = ["cortex-m0", "cortex-m3", "cortex-m4", "cortex-m7", "cortex-m33",
           "cortex-m55"]
CORES_A = ["cortex-a7", "cortex-a9", "cortex-a15", "cortex-a35", "cortex-a53",
           "cortex-a55", "cortex-a57", "cortex-a72", "cortex-a76"]
