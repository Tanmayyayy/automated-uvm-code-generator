// Builds the environment and handles reset, end of test and the final verdict.
// Child tests override run_sequences().
class sync_fifo_base_test extends uvm_test;
    `uvm_component_utils(sync_fifo_base_test)

    sync_fifo_env        env;
    virtual sync_fifo_if vif;

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);
        if (!uvm_config_db #(virtual sync_fifo_if)::get(this, "", "vif", vif))
            `uvm_fatal("NOVIF", "No virtual interface was set for the test")
        env = sync_fifo_env::type_id::create("env", this);
    endfunction

    virtual task run_phase(uvm_phase phase);
        phase.raise_objection(this);
        vif.apply_reset();
        run_sequences();
        repeat (3) @(posedge vif.clk);  // let the last item reach the scoreboard
        phase.drop_objection(this);
    endtask

    virtual task run_sequences();
    endtask

    virtual function void report_phase(uvm_phase phase);
        uvm_report_server server = uvm_report_server::get_server();
        super.report_phase(phase);
        if (server.get_severity_count(UVM_ERROR) + server.get_severity_count(UVM_FATAL) == 0)
            `uvm_info("RESULT", "TEST PASSED", UVM_NONE)
        else
            `uvm_info("RESULT", "TEST FAILED", UVM_NONE)
    endfunction

endclass

// Fills the FIFO past full, then drains it past empty.
class sync_fifo_smoke_test extends sync_fifo_base_test;
    `uvm_component_utils(sync_fifo_smoke_test)

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual task run_sequences();
        sync_fifo_write_seq write_seq = sync_fifo_write_seq::type_id::create("write_seq");
        sync_fifo_read_seq  read_seq  = sync_fifo_read_seq::type_id::create("read_seq");
        write_seq.num_items = DEPTH + 4;
        read_seq.num_items  = DEPTH + 4;
        write_seq.start(env.agent.sequencer);
        read_seq.start(env.agent.sequencer);
    endtask

endclass

// Random traffic whose write/read balance changes every block, so the FIFO
// spends time full, empty and in between.
class sync_fifo_random_test extends sync_fifo_base_test;
    `uvm_component_utils(sync_fifo_random_test)

    int unsigned num_blocks = 40;

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual task run_sequences();
        repeat (num_blocks) begin
            sync_fifo_weighted_seq seq = sync_fifo_weighted_seq::type_id::create("seq");
            seq.num_items = 50;
            seq.wr_weight = $urandom_range(9, 1);
            seq.rd_weight = $urandom_range(9, 1);
            seq.start(env.agent.sequencer);
        end
    endtask

endclass

// Applies reset in the middle of random traffic.
class sync_fifo_reset_test extends sync_fifo_random_test;
    `uvm_component_utils(sync_fifo_reset_test)

    function new(string name, uvm_component parent);
        super.new(name, parent);
        num_blocks = 10;
    endfunction

    virtual task run_sequences();
        fork
            super.run_sequences();
            repeat (5) begin
                repeat ($urandom_range(80, 20)) @(posedge vif.clk);
                vif.apply_reset(2);
            end
        join
    endtask

endclass
