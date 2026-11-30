// DEMO_TIMER APB register block (sample RTL for `chipemu rtl-scan`)
module demo_timer_regs (
  input  logic        pclk, presetn, psel, penable, pwrite,
  input  logic [11:0] paddr,
  input  logic [31:0] pwdata,
  output logic [31:0] prdata,
  output logic        irq
);
  localparam logic [11:0] ADDR_CTRL    = 12'h000;
  localparam logic [11:0] ADDR_LOAD    = 12'h004;
  localparam logic [11:0] ADDR_VALUE   = 12'h008;
  localparam logic [11:0] ADDR_INTSTAT = 12'h00C;

  logic [2:0]  ctrl;   // [0] EN, [1] IE, [2] PERIODIC
  logic [31:0] load, value;
  logic        intf;

  always_ff @(posedge pclk or negedge presetn)
    if (!presetn) begin ctrl <= '0; load <= '0; intf <= 1'b0; end
    else if (psel && penable && pwrite)
      case (paddr)
        ADDR_CTRL:    ctrl <= pwdata[2:0];
        ADDR_LOAD:    load <= pwdata;
        ADDR_INTSTAT: if (pwdata[0]) intf <= 1'b0;   // W1C
        default: ;
      endcase

  always_comb
    case (paddr)
      12'h000: prdata = {29'b0, ctrl};
      12'h004: prdata = load;
      12'h008: prdata = value;
      12'h00C: prdata = {31'b0, intf};
      default: prdata = '0;
    endcase
  assign irq = intf & ctrl[1];
endmodule
