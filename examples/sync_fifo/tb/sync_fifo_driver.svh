// Drives one item per clock cycle, and idles the inputs when there is none.
class sync_fifo_driver extends uvm_driver #(sync_fifo_seq_item);
    `uvm_component_utils(sync_fifo_driver)

    virtual sync_fifo_if vif;

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual function void build_phase(uvm_phase phase);
        super.build_phase(phase);
        if (!uvm_config_db #(virtual sync_fifo_if)::get(this, "", "vif", vif))
            `uvm_fatal("NOVIF", "No virtual interface was set for the driver")
    endfunction

    virtual task run_phase(uvm_phase phase);
        forever begin
            seq_item_port.try_next_item(req);
            @(vif.drv_cb);
            if (req == null) begin
                drive_idle();
            end else begin
                drive_item(req);
                seq_item_port.item_done();
            end
        end
    endtask

    virtual task drive_item(sync_fifo_seq_item item);
        vif.drv_cb.wr_en   <= item.wr_en;
        vif.drv_cb.wr_data <= item.wr_data;
        vif.drv_cb.rd_en   <= item.rd_en;
    endtask

    virtual task drive_idle();
        vif.drv_cb.wr_en   <= 1'b0;
        vif.drv_cb.wr_data <= '0;
        vif.drv_cb.rd_en   <= 1'b0;
    endtask

endclass
