// Arm Cortex-M3 processor (black box).
//
// The Cortex-M3 RTL is licensed from Arm and is not part of this package;
// this file only declares the integration ports RS3100 uses so the top level
// elaborates. Configuration of the licensed core in RS3100:
//   NUM_IRQ = 32 external interrupts, 3 priority bits, no MPU,
//   bit-banding present, SysTick clocked from HCLK, little endian,
//   reset: SP and PC read from the vector table at address 0x0000_0000.
(* blackbox *)
module cm3_core #(
    parameter integer NUM_IRQ = 32
) (
    input  wire               HCLK,
    input  wire               HRESETn,
    // AHB-Lite system bus master (code + system + peripheral regions)
    output wire [31:0]        HADDR,
    output wire [1:0]         HTRANS,
    output wire               HWRITE,
    output wire [2:0]         HSIZE,
    output wire [31:0]        HWDATA,
    input  wire [31:0]        HRDATA,
    input  wire               HREADY,
    input  wire               HRESP,
    input  wire [NUM_IRQ-1:0] IRQ,
    input  wire               NMI,
    output wire               SYSRESETREQ
);
endmodule
