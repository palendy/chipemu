// RS3100 system control block (in-house RTL).
//
// 32-bit Wishbone slave, word registers. Offsets (byte):
//   0x00 CHIPID   RO  product/revision id
//   0x04 RSTSTAT  RW1C reset cause: [0] power-on, [1] watchdog, [2] software
//   0x08 SWRST    WO  write KEY 0x5A5A0001 to request a system reset
//   0x0C CLKEN    RW  peripheral clock enables (see CLK_* below)
//   0x10 CLKRDY   RO  clock-ready status; each bit follows CLKEN after the
//                     clock gate settles (RDY_DELAY cycles)
//   0x14 SCRATCH  RW  survives software reset (not cleared by SWRST)
module rs3100_sysctrl #(
    parameter [31:0] CHIP_ID   = 32'h3100_0A01,
    parameter integer RDY_DELAY = 16
) (
    input  wire        clk,
    input  wire        por_n,          // power-on reset, active low
    input  wire        rst_n,          // system reset, active low
    input  wire        wdt_rst,        // watchdog reset event (pulse)
    // wishbone slave
    input  wire [4:0]  wb_adr,         // byte address [4:0]
    input  wire [31:0] wb_dat_w,
    output reg  [31:0] wb_dat_r,
    input  wire        wb_we,
    input  wire        wb_stb,
    output reg         wb_ack,
    // to the clock/reset unit
    output wire [4:0]  clken,
    output wire [4:0]  clkrdy,
    output reg         swrst_req
);
    // CLKEN bits
    localparam CLK_UART0 = 0, CLK_I2C0 = 1, CLK_SPI0 = 2, CLK_GPIO0 = 3, CLK_TIMER0 = 4;
    localparam [4:0] CLKEN_RESET = 5'b1_0000;      // only TIMER0 runs after reset

    reg [2:0]  rststat;
    reg [4:0]  clken_q;
    reg [4:0]  rdy_q;
    reg [7:0]  rdy_cnt [0:4];
    reg [31:0] scratch;
    reg        sw_pending;

    assign clken  = clken_q;
    assign clkrdy = rdy_q;

    wire wr = wb_stb & wb_we & ~wb_ack;

    integer i;
    always @(posedge clk or negedge por_n) begin
        if (!por_n) begin
            rststat    <= 3'b001;
            scratch    <= 32'h0;
            sw_pending <= 1'b0;
        end else begin
            if (wdt_rst)
                rststat[1] <= 1'b1;
            if (sw_pending && !rst_n)
                rststat[2] <= 1'b1;
            if (!rst_n)
                sw_pending <= 1'b0;
            if (wr && wb_adr[4:2] == 3'd1)
                rststat <= rststat & ~wb_dat_w[2:0];
            if (wr && wb_adr[4:2] == 3'd5)
                scratch <= wb_dat_w;
            if (wr && wb_adr[4:2] == 3'd2 && wb_dat_w == 32'h5A5A_0001)
                sw_pending <= 1'b1;
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            clken_q   <= CLKEN_RESET;
            rdy_q     <= CLKEN_RESET;
            swrst_req <= 1'b0;
            for (i = 0; i < 5; i = i + 1)
                rdy_cnt[i] <= 8'd0;
        end else begin
            swrst_req <= wr && wb_adr[4:2] == 3'd2 && wb_dat_w == 32'h5A5A_0001;
            if (wr && wb_adr[4:2] == 3'd3)
                clken_q <= wb_dat_w[4:0];
            for (i = 0; i < 5; i = i + 1) begin
                if (clken_q[i] == rdy_q[i])
                    rdy_cnt[i] <= 8'd0;
                else if (rdy_cnt[i] == RDY_DELAY - 1)
                    rdy_q[i] <= clken_q[i];
                else
                    rdy_cnt[i] <= rdy_cnt[i] + 8'd1;
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wb_ack   <= 1'b0;
            wb_dat_r <= 32'h0;
        end else begin
            wb_ack <= wb_stb & ~wb_ack;
            case (wb_adr[4:2])
                3'd0: wb_dat_r <= CHIP_ID;
                3'd1: wb_dat_r <= {29'h0, rststat};
                3'd3: wb_dat_r <= {27'h0, clken_q};
                3'd4: wb_dat_r <= {27'h0, rdy_q};
                3'd5: wb_dat_r <= scratch;
                default: wb_dat_r <= 32'h0;     // SWRST reads 0
            endcase
        end
    end
endmodule
