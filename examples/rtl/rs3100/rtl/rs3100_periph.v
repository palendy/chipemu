// RS3100 peripheral subsystem: APB-class peripherals behind one 32-bit
// Wishbone slave port at 0x4000_0000 (64 KB window, 4 KB per block).
//
//   0x4000_0000 SYSCTRL  in-house            rs3100_sysctrl
//   0x4000_1000 TIMER0   in-house            rs3100_timer
//   0x4000_2000 UART0    OpenCores uart16550 uart_top        (8-bit, see below)
//   0x4000_3000 I2C0     OpenCores i2c       i2c_master_top  (8-bit)
//   0x4000_4000 SPI0     OpenCores simple_spi simple_spi_top (8-bit)
//   0x4000_5000 GPIO0    OpenCores gpio      gpio_top        (32-bit, 31 lines)
//
// 8-bit IP is integrated with a register stride of 4 bytes: register n of the
// IP is at byte offset 4*n (IP address = wb_adr[4:2]), data on bits [7:0],
// bits [31:8] read as 0. Byte, halfword and word accesses all reach the IP.
//
// Clock gating: block n is reachable only while SYSCTRL CLKRDY[n] is 1. While
// it is 0 the interconnect answers for the block: reads return 0, writes are
// dropped. CLKRDY bit order: UART0, I2C0, SPI0, GPIO0, TIMER0.
//
// Unmapped offsets in the window read 0 and ignore writes (no bus error).
//
// Interrupt outputs (to the CPU's IRQ inputs, see rs3100_top):
//   irq[0] TIMER0, irq[1] UART0, irq[2] I2C0, irq[3] SPI0, irq[4] GPIO0
module rs3100_periph (
    input  wire        clk,
    input  wire        por_n,
    input  wire        rst_n,
    // Wishbone slave (classic, 32-bit)
    input  wire [15:0] wb_adr,
    input  wire [31:0] wb_dat_w,
    output reg  [31:0] wb_dat_r,
    input  wire [3:0]  wb_sel,
    input  wire        wb_we,
    input  wire        wb_cyc,
    input  wire        wb_stb,
    output wire        wb_ack,
    output wire [4:0]  irq,
    output wire        swrst_req,
    // UART0
    output wire        uart0_tx,
    input  wire        uart0_rx,
    // I2C0 (open drain: pad drives 0 when *_oen is 0)
    output wire        i2c0_scl_o,
    output wire        i2c0_scl_oen,
    input  wire        i2c0_scl_i,
    output wire        i2c0_sda_o,
    output wire        i2c0_sda_oen,
    input  wire        i2c0_sda_i,
    // SPI0 (chip selects are GPIO0 lines on the board)
    output wire        spi0_sck,
    output wire        spi0_mosi,
    input  wire        spi0_miso,
    // GPIO0
    output wire [30:0] gpio0_o,
    output wire [30:0] gpio0_oe,
    input  wire [30:0] gpio0_i
);
    wire [3:0] blk = wb_adr[15:12];
    wire       req = wb_cyc & wb_stb;
    wire [4:0] clken, clkrdy;
    // CLKRDY order: UART0, I2C0, SPI0, GPIO0, TIMER0
    wire rdy_timer = clkrdy[4], rdy_uart = clkrdy[0], rdy_i2c = clkrdy[1],
         rdy_spi = clkrdy[2], rdy_gpio = clkrdy[3];

    wire sel_sys   = req & blk == 4'd0;
    wire sel_timer = req & blk == 4'd1 & rdy_timer;
    wire sel_uart  = req & blk == 4'd2 & rdy_uart;
    wire sel_i2c   = req & blk == 4'd3 & rdy_i2c;
    wire sel_spi   = req & blk == 4'd4 & rdy_spi;
    wire sel_gpio  = req & blk == 4'd5 & rdy_gpio;
    wire sel_none  = req & ~(sel_sys | sel_timer | sel_uart | sel_i2c | sel_spi | sel_gpio);

    wire [31:0] d_sys, d_timer, d_gpio;
    wire [7:0]  d_uart, d_i2c, d_spi;
    wire        a_sys, a_timer, a_uart, a_i2c, a_spi, a_gpio;
    reg         a_none;

    always @(posedge clk or negedge rst_n)
        if (!rst_n) a_none <= 1'b0;
        else        a_none <= sel_none & ~a_none;

    assign wb_ack = a_sys | a_timer | a_uart | a_i2c | a_spi | a_gpio | a_none;

    always @(*) begin
        case (1'b1)
            sel_sys:   wb_dat_r = d_sys;
            sel_timer: wb_dat_r = d_timer;
            sel_uart:  wb_dat_r = {24'h0, d_uart};
            sel_i2c:   wb_dat_r = {24'h0, d_i2c};
            sel_spi:   wb_dat_r = {24'h0, d_spi};
            sel_gpio:  wb_dat_r = d_gpio;
            default:   wb_dat_r = 32'h0;
        endcase
    end

    rs3100_sysctrl u_sys (
        .clk(clk), .por_n(por_n), .rst_n(rst_n), .wdt_rst(1'b0),
        .wb_adr(wb_adr[4:0]), .wb_dat_w(wb_dat_w), .wb_dat_r(d_sys), .wb_we(wb_we),
        .wb_stb(sel_sys), .wb_ack(a_sys),
        .clken(clken), .clkrdy(clkrdy), .swrst_req(swrst_req));

    rs3100_timer u_timer (
        .clk(clk), .rst_n(rst_n),
        .wb_adr(wb_adr[4:0]), .wb_dat_w(wb_dat_w), .wb_dat_r(d_timer), .wb_we(wb_we),
        .wb_stb(sel_timer), .wb_ack(a_timer), .irq(irq[0]));

    uart_top u_uart (
        .wb_clk_i(clk), .wb_rst_i(~rst_n),
        .wb_adr_i(wb_adr[4:2]), .wb_dat_i(wb_dat_w[7:0]), .wb_dat_o(d_uart),
        .wb_we_i(wb_we), .wb_stb_i(sel_uart), .wb_cyc_i(sel_uart), .wb_sel_i(4'b0001),
        .wb_ack_o(a_uart), .int_o(irq[1]),
        .stx_pad_o(uart0_tx), .srx_pad_i(uart0_rx),
        .rts_pad_o(), .cts_pad_i(1'b0), .dtr_pad_o(), .dsr_pad_i(1'b0),
        .ri_pad_i(1'b0), .dcd_pad_i(1'b0)
`ifdef UART_HAS_BAUDRATE_OUTPUT
        , .baud_o()
`endif
    );

    i2c_master_top #(.ARST_LVL(1'b0)) u_i2c (
        .wb_clk_i(clk), .wb_rst_i(~rst_n), .arst_i(rst_n),
        .wb_adr_i(wb_adr[4:2]), .wb_dat_i(wb_dat_w[7:0]), .wb_dat_o(d_i2c),
        .wb_we_i(wb_we), .wb_stb_i(sel_i2c), .wb_cyc_i(sel_i2c),
        .wb_ack_o(a_i2c), .wb_inta_o(irq[2]),
        .scl_pad_i(i2c0_scl_i), .scl_pad_o(i2c0_scl_o), .scl_padoen_o(i2c0_scl_oen),
        .sda_pad_i(i2c0_sda_i), .sda_pad_o(i2c0_sda_o), .sda_padoen_o(i2c0_sda_oen));

    simple_spi_top u_spi (
        .clk_i(clk), .rst_i(rst_n),
        .cyc_i(sel_spi), .stb_i(sel_spi), .adr_i(wb_adr[3:2]), .we_i(wb_we),
        .dat_i(wb_dat_w[7:0]), .dat_o(d_spi), .ack_o(a_spi), .inta_o(irq[3]),
        .sck_o(spi0_sck), .mosi_o(spi0_mosi), .miso_i(spi0_miso));

    gpio_top u_gpio (
        .wb_clk_i(clk), .wb_rst_i(~rst_n), .wb_cyc_i(sel_gpio),
        .wb_adr_i(wb_adr[7:0]), .wb_dat_i(wb_dat_w), .wb_sel_i(wb_sel), .wb_we_i(wb_we),
        .wb_stb_i(sel_gpio), .wb_dat_o(d_gpio), .wb_ack_o(a_gpio), .wb_err_o(),
        .wb_inta_o(irq[4]),
`ifdef GPIO_AUX_IMPLEMENT
        .aux_i(31'h0),
`endif
`ifdef GPIO_CLKPAD
        .clk_pad_i(1'b0),
`endif
        .ext_pad_i(gpio0_i), .ext_pad_o(gpio0_o), .ext_padoe_o(gpio0_oe));
endmodule
