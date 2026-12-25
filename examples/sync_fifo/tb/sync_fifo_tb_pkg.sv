package sync_fifo_tb_pkg;

    import uvm_pkg::*;
    `include "uvm_macros.svh"
    import sync_fifo_params_pkg::*;

    `include "sync_fifo_seq_item.svh"
    `include "sync_fifo_sequencer.svh"
    `include "sync_fifo_driver.svh"
    `include "sync_fifo_monitor.svh"
    `include "sync_fifo_agent.svh"
    `include "sync_fifo_scoreboard.svh"
    `include "sync_fifo_coverage.svh"
    `include "sync_fifo_env.svh"
    `include "sync_fifo_seq_lib.svh"
    `include "sync_fifo_test_lib.svh"

endpackage
