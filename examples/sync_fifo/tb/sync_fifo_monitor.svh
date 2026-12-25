// Samples every pin once per clock cycle and broadcasts the result.
class sync_fifo_monitor extends uvm_monitor;
    `uvm_component_utils(sync_fifo_monitor)

    virtual sync_fifo_if vif;
    uvm_analysis_port #(sync_fifo_seq_item) ap;

    function new(string name, uvm_component parent);
        super.new(name, parent);
        ap = new("ap", this);
    endfunction

    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);
        if (!uvm_config_db #(virtual sync_fifo_if)::get(this, "", "vif", vif))
            `uvm_fatal("NOVIF", "No virtual interface was set for the monitor")
    endfunction

    virtual task run_phase(uvm_phase phase);
        sync_fifo_seq_item item;
        forever begin
            @(vif.mon_cb);
            item = sync_fifo_seq_item::type_id::create("item");
            item.rst_n   = vif.mon_cb.rst_n;
            item.wr_en   = vif.mon_cb.wr_en;
            item.wr_data = vif.mon_cb.wr_data;
            item.rd_en   = vif.mon_cb.rd_en;
            item.rd_data = vif.mon_cb.rd_data;
            item.full    = vif.mon_cb.full;
            item.empty   = vif.mon_cb.empty;
            item.count   = vif.mon_cb.count;
            `uvm_info("MON", item.convert2string(), UVM_HIGH)
            ap.write(item);
        end
    endtask

endclass
