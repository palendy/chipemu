// RS3100 general purpose timer (in-house RTL).
//
// 32-bit down counter. Offsets (byte):
//   0x00 LOAD    RW  reload value; writing LOAD also restarts the count
//   0x04 VALUE   RO  current count
//   0x08 CTRL    RW  [0] EN, [1] IE, [2] PERIODIC (0 = one-shot), [15:8] PRESC
//   0x0C INTCLR  WO  any write clears the interrupt
//   0x10 RIS     RO  [0] raw interrupt status
//   0x14 MIS     RO  [0] masked interrupt status = RIS & IE
//
// The counter decrements once every PRESC+1 clocks while EN=1. When it is 0
// at a decrement, RIS is set and the counter reloads LOAD (period = LOAD+1
// counts). In one-shot mode the timer clears EN instead of reloading.
module rs3100_timer (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [4:0]  wb_adr,
    input  wire [31:0] wb_dat_w,
    output reg  [31:0] wb_dat_r,
    input  wire        wb_we,
    input  wire        wb_stb,
    output reg         wb_ack,
    output wire        irq
);
    reg [31:0] load, value;
    reg        en, ie, periodic, ris;
    reg [7:0]  presc, pcnt;

    wire wr = wb_stb & wb_we & ~wb_ack;
    assign irq = ris & ie;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            load <= 32'h0; value <= 32'h0;
            en <= 1'b0; ie <= 1'b0; periodic <= 1'b0; ris <= 1'b0;
            presc <= 8'h0; pcnt <= 8'h0;
        end else begin
            if (en) begin
                if (pcnt == presc) begin
                    pcnt <= 8'h0;
                    if (value == 32'h0) begin
                        ris <= 1'b1;
                        value <= load;
                        if (!periodic)
                            en <= 1'b0;
                    end else begin
                        value <= value - 32'h1;
                    end
                end else begin
                    pcnt <= pcnt + 8'h1;
                end
            end
            if (wr) begin
                case (wb_adr[4:2])
                    3'd0: begin load <= wb_dat_w; value <= wb_dat_w; pcnt <= 8'h0; end
                    3'd2: begin
                        if (wb_dat_w[0] && !en) begin
                            value <= load;      // start: count from LOAD
                            pcnt  <= 8'h0;
                        end
                        en       <= wb_dat_w[0];
                        ie       <= wb_dat_w[1];
                        periodic <= wb_dat_w[2];
                        presc    <= wb_dat_w[15:8];
                    end
                    3'd3: ris <= 1'b0;
                    default: ;
                endcase
            end
        end
    end

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wb_ack <= 1'b0;
            wb_dat_r <= 32'h0;
        end else begin
            wb_ack <= wb_stb & ~wb_ack;
            case (wb_adr[4:2])
                3'd0: wb_dat_r <= load;
                3'd1: wb_dat_r <= value;
                3'd2: wb_dat_r <= {16'h0, presc, 5'h0, periodic, ie, en};
                3'd4: wb_dat_r <= {31'h0, ris};
                3'd5: wb_dat_r <= {31'h0, ris & ie};
                default: wb_dat_r <= 32'h0;
            endcase
        end
    end
endmodule
