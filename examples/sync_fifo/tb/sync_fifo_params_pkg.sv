// Values shared by the DUT, the interface and the testbench classes.
package sync_fifo_params_pkg;

    parameter int DATA_WIDTH  = 8;
    parameter int DEPTH       = 16;
    parameter int COUNT_WIDTH = $clog2(DEPTH + 1);

    parameter int CLK_PERIOD_NS = 10;

endpackage
