// RS3100 top level.
//
// Clock: one 50 MHz system clock (board crystal XTAL50, no PLL) drives the
// CPU, the bus and every peripheral.
//
// Memory map (decoded here on the CPU's AHB-Lite bus):
//   0x0000_0000 - 0x0003_FFFF  FLASH  256 KB  on-chip NOR, execute in place, boot
//   0x2000_0000 - 0x2000_FFFF  SRAM    64 KB
//   0x4000_0000 - 0x4000_FFFF  peripherals (rs3100_periph, AHB->Wishbone bridge)
//   anything else: AHB ERROR response (bus fault)
//
// Interrupts: rs3100_periph irq[4:0] -> CPU IRQ[4:0] (IRQ0 TIMER0, IRQ1 UART0,
// IRQ2 I2C0, IRQ3 SPI0, IRQ4 GPIO0); IRQ[31:5] tied low.
//
// Resets: por_n (pin PORn) resets everything; SYSRESETREQ from the CPU and
// SYSCTRL SWRST both pulse the system reset (rst_n), which does not clear
// SYSCTRL RSTSTAT/SCRATCH.
module rs3100_top (
    input  wire        XTAL50,
    input  wire        PORn,
    output wire        UART0_TX,
    input  wire        UART0_RX,
    inout  wire        I2C0_SCL,
    inout  wire        I2C0_SDA,
    output wire        SPI0_SCK,
    output wire        SPI0_MOSI,
    input  wire        SPI0_MISO,
    inout  wire [30:0] GPIO0
);
    wire clk = XTAL50;

    // ---- reset: PORn or a system reset request, held for 4 cycles
    wire sysreq_cpu, sysreq_sw;
    reg [3:0] rst_sh;
    always @(posedge clk or negedge PORn)
        if (!PORn)                         rst_sh <= 4'h0;
        else if (sysreq_cpu || sysreq_sw)  rst_sh <= 4'h0;
        else                               rst_sh <= {rst_sh[2:0], 1'b1};
    wire rst_n = rst_sh[3];

    // ---- CPU
    wire [31:0] haddr, hwdata, hrdata;
    wire [1:0]  htrans;
    wire        hwrite, hready, hresp;
    wire [2:0]  hsize;
    wire [4:0]  periph_irq;

    cm3_core #(.NUM_IRQ(32)) u_cpu (
        .HCLK(clk), .HRESETn(rst_n),
        .HADDR(haddr), .HTRANS(htrans), .HWRITE(hwrite), .HSIZE(hsize),
        .HWDATA(hwdata), .HRDATA(hrdata), .HREADY(hready), .HRESP(hresp),
        .IRQ({27'h0, periph_irq}), .NMI(1'b0), .SYSRESETREQ(sysreq_cpu));

    // ---- AHB decode
    reg  [1:0]  dsel;            // data-phase select: 0 flash, 1 sram, 2 periph, 3 error
    wire        aphase = htrans[1] & hready;
    wire [1:0]  asel = (haddr[31:18] == 14'h0000) ? 2'd0 :
                       (haddr[31:16] == 16'h2000) ? 2'd1 :
                       (haddr[31:16] == 16'h4000) ? 2'd2 : 2'd3;
    always @(posedge clk or negedge rst_n)
        if (!rst_n)      dsel <= 2'd0;
        else if (aphase) dsel <= asel;

    wire [31:0] rd_flash, rd_sram, rd_periph;
    wire        rdy_periph, err_rdy;
    assign hrdata = dsel == 2'd0 ? rd_flash : dsel == 2'd1 ? rd_sram : rd_periph;
    assign hready = dsel == 2'd2 ? rdy_periph : dsel == 2'd3 ? err_rdy : 1'b1;
    assign hresp  = dsel == 2'd3;

    rs3100_flash u_flash (.clk(clk), .haddr(haddr), .sel(aphase & asel == 2'd0), .rdata(rd_flash));
    rs3100_sram  u_sram  (.clk(clk), .haddr(haddr), .hsize(hsize), .hwrite(hwrite),
                          .sel(aphase & asel == 2'd1), .hwdata(hwdata), .rdata(rd_sram));
    rs3100_ahb_err u_err (.clk(clk), .rst_n(rst_n), .start(aphase & asel == 2'd3), .hready(err_rdy));

    // ---- peripherals through the AHB -> Wishbone bridge
    wire [15:0] wb_adr;
    wire [31:0] wb_dat_w, wb_dat_r;
    wire [3:0]  wb_sel;
    wire        wb_we, wb_cyc, wb_stb, wb_ack;
    rs3100_ahb2wb u_bridge (
        .clk(clk), .rst_n(rst_n),
        .haddr(haddr), .htrans(htrans), .hwrite(hwrite), .hsize(hsize), .hwdata(hwdata),
        .hsel(aphase & asel == 2'd2), .hrdata(rd_periph), .hready_out(rdy_periph),
        .wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_dat_r(wb_dat_r), .wb_sel(wb_sel),
        .wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb), .wb_ack(wb_ack));

    wire        scl_o, scl_oen, sda_o, sda_oen;
    wire [30:0] gpio_o, gpio_oe;
    rs3100_periph u_periph (
        .clk(clk), .por_n(PORn), .rst_n(rst_n),
        .wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_dat_r(wb_dat_r), .wb_sel(wb_sel),
        .wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb), .wb_ack(wb_ack),
        .irq(periph_irq), .swrst_req(sysreq_sw),
        .uart0_tx(UART0_TX), .uart0_rx(UART0_RX),
        .i2c0_scl_o(scl_o), .i2c0_scl_oen(scl_oen), .i2c0_scl_i(I2C0_SCL),
        .i2c0_sda_o(sda_o), .i2c0_sda_oen(sda_oen), .i2c0_sda_i(I2C0_SDA),
        .spi0_sck(SPI0_SCK), .spi0_mosi(SPI0_MOSI), .spi0_miso(SPI0_MISO),
        .gpio0_o(gpio_o), .gpio0_oe(gpio_oe), .gpio0_i(GPIO0));

    assign I2C0_SCL = scl_oen ? 1'bz : scl_o;
    assign I2C0_SDA = sda_oen ? 1'bz : sda_o;
    genvar g;
    generate for (g = 0; g < 31; g = g + 1) begin : pads
        assign GPIO0[g] = gpio_oe[g] ? gpio_o[g] : 1'bz;
    end endgenerate
endmodule

// 256 KB flash, read-only on the bus (programmed by the debugger/ISP).
module rs3100_flash (input wire clk, input wire [31:0] haddr, input wire sel,
                     output reg [31:0] rdata);
    reg [31:0] mem [0:65535];
    reg [15:0] a;
    always @(posedge clk) if (sel) a <= haddr[17:2];
    always @(*) rdata = mem[a];
endmodule

// 64 KB SRAM with byte/halfword/word writes.
module rs3100_sram (input wire clk, input wire [31:0] haddr, input wire [2:0] hsize,
                    input wire hwrite, input wire sel, input wire [31:0] hwdata,
                    output wire [31:0] rdata);
    reg [31:0] mem [0:16383];
    reg [13:0] a;
    reg        w;
    reg [3:0]  be;
    always @(posedge clk) begin
        if (sel) begin
            a <= haddr[15:2];
            w <= hwrite;
            be <= hsize == 3'd0 ? (4'b0001 << haddr[1:0]) :
                  hsize == 3'd1 ? (haddr[1] ? 4'b1100 : 4'b0011) : 4'b1111;
        end else begin
            w <= 1'b0;
        end
        if (w) begin
            if (be[0]) mem[a][7:0]   <= hwdata[7:0];
            if (be[1]) mem[a][15:8]  <= hwdata[15:8];
            if (be[2]) mem[a][23:16] <= hwdata[23:16];
            if (be[3]) mem[a][31:24] <= hwdata[31:24];
        end
    end
    assign rdata = mem[a];
endmodule

// Two-cycle AHB ERROR response for unmapped addresses.
module rs3100_ahb_err (input wire clk, input wire rst_n, input wire start, output wire hready);
    reg busy;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) busy <= 1'b0;
        else        busy <= start;
    assign hready = ~busy;
endmodule
