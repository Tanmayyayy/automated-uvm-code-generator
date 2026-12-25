class sync_fifo_agent extends uvm_agent;
    `uvm_component_utils(sync_fifo_agent)

    sync_fifo_sequencer sequencer;
    sync_fifo_driver    driver;
    sync_fifo_monitor   monitor;

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);
        monitor = sync_fifo_monitor::type_id::create("monitor", this);
        if (get_is_active() == UVM_ACTIVE) begin
            sequencer = sync_fifo_sequencer::type_id::create("sequencer", this);
            driver    = sync_fifo_driver::type_id::create("driver", this);
        end
    endfunction

    virtual function void connect_phase(uvm_phase phase);
        super.connect_phase(phase);
        if (get_is_active() == UVM_ACTIVE)
            driver.seq_item_port.connect(sequencer.seq_item_export);
    endfunction

endclass
