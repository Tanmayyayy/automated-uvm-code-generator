class sync_fifo_env extends uvm_env;
    `uvm_component_utils(sync_fifo_env)

    sync_fifo_agent      agent;
    sync_fifo_scoreboard scoreboard;
    sync_fifo_coverage   coverage;

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);
        agent      = sync_fifo_agent::type_id::create("agent", this);
        scoreboard = sync_fifo_scoreboard::type_id::create("scoreboard", this);
        coverage   = sync_fifo_coverage::type_id::create("coverage", this);
    endfunction

    virtual function void connect_phase(uvm_phase phase);
        super.connect_phase(phase);
        agent.monitor.ap.connect(scoreboard.analysis_export);
        agent.monitor.ap.connect(coverage.analysis_export);
    endfunction

endclass
