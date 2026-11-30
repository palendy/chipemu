// AHB-Lite slave -> Wishbone classic master bridge for the peripheral window.
// One transfer at a time; HREADY is low until the Wishbone ack.
// Wishbone byte selects follow HSIZE/HADDR[1:0]; data is not lane-shifted, so
// a byte access at offset 4*n+0 reaches an 8-bit register on bits [7:0].
module rs3100_ahb2wb (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [31:0] haddr,
    input  wire [1:0]  htrans,
    input  wire        hwrite,
    input  wire [2:0]  hsize,
    input  wire [31:0] hwdata,
    input  wire        hsel,          // address phase select (HTRANS valid & HREADY)
    output reg  [31:0] hrdata,
    output wire        hready_out,
    output reg  [15:0] wb_adr,
    output reg  [31:0] wb_dat_w,
    input  wire [31:0] wb_dat_r,
    output reg  [3:0]  wb_sel,
    output reg         wb_we,
    output reg         wb_cyc,
    output reg         wb_stb,
    input  wire        wb_ack
);
    reg pend_w;                       // write: data arrives one cycle after address
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wb_cyc <= 1'b0; wb_stb <= 1'b0; wb_we <= 1'b0; pend_w <= 1'b0;
            wb_adr <= 16'h0; wb_sel <= 4'h0; wb_dat_w <= 32'h0; hrdata <= 32'h0;
        end else begin
            if (hsel) begin
                wb_adr <= haddr[15:0];
                wb_we  <= hwrite;
                wb_sel <= hsize == 3'd0 ? (4'b0001 << haddr[1:0]) :
                          hsize == 3'd1 ? (haddr[1] ? 4'b1100 : 4'b0011) : 4'b1111;
                if (hwrite) pend_w <= 1'b1;
                else begin wb_cyc <= 1'b1; wb_stb <= 1'b1; end
            end else if (pend_w) begin
                pend_w <= 1'b0;
                wb_dat_w <= hwdata;
                wb_cyc <= 1'b1; wb_stb <= 1'b1;
            end else if (wb_stb && wb_ack) begin
                wb_cyc <= 1'b0; wb_stb <= 1'b0;
                hrdata <= wb_dat_r;
            end
        end
    end
    assign hready_out = ~(pend_w | wb_stb);
endmodule
