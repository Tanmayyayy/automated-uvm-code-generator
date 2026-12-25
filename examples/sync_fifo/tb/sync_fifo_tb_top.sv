module sync_fifo_tb_top;

    timeunit 1ns;
    timeprecision 1ps;

    import uvm_pkg::*;
    import sync_fifo_params_pkg::*;
    import sync_fifo_tb_pkg::*;

    logic clk = 1'b0;
    always #(CLK_PERIOD_NS / 2.0) clk = ~clk;

    sync_fifo_if dut_if (.clk(clk));

    sync_fifo #(
        .DATA_WIDTH(DATA_WIDTH),
        .DEPTH     (DEPTH)
    ) dut (
        .clk    (clk),
        .rst_n  (dut_if.rst_n),
        .wr_en  (dut_if.wr_en),
        .wr_data(dut_if.wr_data),
        .rd_en  (dut_if.rd_en),
        .rd_data(dut_if.rd_data),
        .full   (dut_if.full),
        .empty  (dut_if.empty),
        .count  (dut_if.count)
    );

    initial begin
        uvm_config_db #(virtual sync_fifo_if)::set(null, "*", "vif", dut_if);
        run_test();
    end

endmodule
