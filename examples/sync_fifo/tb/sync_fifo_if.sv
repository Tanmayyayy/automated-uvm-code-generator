// Signals, clocking blocks, reset task and protocol checks for sync_fifo.
interface sync_fifo_if (
    input logic clk
);
    import uvm_pkg::*;
    `include "uvm_macros.svh"
    import sync_fifo_params_pkg::*;

    // Inputs of the DUT start at their idle value.
    logic                   rst_n   = 1'b1;
    logic                   wr_en   = 1'b0;
    logic [DATA_WIDTH-1:0]  wr_data = '0;
    logic                   rd_en   = 1'b0;

    // Outputs of the DUT.
    logic [DATA_WIDTH-1:0]  rd_data;
    logic                   full;
    logic                   empty;
    logic [COUNT_WIDTH-1:0] count;

    // Inputs change 1 ns after the clock edge, away from the DUT's sampling.
    clocking drv_cb @(posedge clk);
        default input #1step output #1ns;
        output wr_en;
        output wr_data;
        output rd_en;
    endclocking

    // Every signal is sampled as it was just before the clock edge.
    clocking mon_cb @(posedge clk);
        default input #1step;
        input rst_n;
        input wr_en;
        input wr_data;
        input rd_en;
        input rd_data;
        input full;
        input empty;
        input count;
    endclocking

    // Reset only changes while the clock is low, so it never races a clock edge.
    task automatic apply_reset(int unsigned cycles = 3);
        if (clk !== 1'b0) @(negedge clk);
        rst_n = 1'b0;
        repeat (cycles) @(negedge clk);
        rst_n = 1'b1;
    endtask

    a_outputs_known: assert property (
        @(posedge clk) disable iff (!rst_n)
        !$isunknown({rd_data, full, empty, count})
    ) else `uvm_error("SVA", "An output is X or Z")

    a_not_full_and_empty: assert property (
        @(posedge clk) disable iff (!rst_n)
        !(full && empty)
    ) else `uvm_error("SVA", "full and empty are both high")

    a_count_in_range: assert property (
        @(posedge clk) disable iff (!rst_n)
        count <= DEPTH
    ) else `uvm_error("SVA", "count is larger than DEPTH")

    a_rd_data_holds: assert property (
        @(posedge clk) disable iff (!rst_n)
        !(rd_en && !empty) |=> $stable(rd_data)
    ) else `uvm_error("SVA", "rd_data changed without an accepted read")

endinterface
