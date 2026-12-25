// Records which input and fill-level combinations the test reached.
class sync_fifo_coverage extends uvm_subscriber #(sync_fifo_seq_item);
    `uvm_component_utils(sync_fifo_coverage)

    sync_fifo_seq_item item;

    covergroup sync_fifo_cg;
        option.per_instance = 1;

        cp_wr_en: coverpoint item.wr_en;
        cp_rd_en: coverpoint item.rd_en;

        cp_wr_data: coverpoint item.wr_data iff (item.wr_en) {
            bins zero  = {0};
            bins other = {[1 : 2**DATA_WIDTH-2]};
            bins ones  = {2**DATA_WIDTH-1};
        }

        cp_level: coverpoint item.count {
            bins empty        = {0};
            bins almost_empty = {1};
            bins middle       = {[2 : DEPTH-2]};
            bins almost_full  = {DEPTH-1};
            bins full         = {DEPTH};
        }

        // Includes writes to a full FIFO and reads from an empty one.
        x_wr_rd_level: cross cp_wr_en, cp_rd_en, cp_level;
    endgroup

    function new(string name, uvm_component parent);
        super.new(name, parent);
        sync_fifo_cg = new();
    endfunction

    virtual function void write(sync_fifo_seq_item t);
        if (t.rst_n !== 1'b1) return;
        item = t;
        sync_fifo_cg.sample();
    endfunction

    virtual function void report_phase(uvm_phase phase);
        super.report_phase(phase);
        `uvm_info("COV", $sformatf("Functional coverage: %0.1f%%",
                                   sync_fifo_cg.get_inst_coverage()), UVM_LOW)
    endfunction

endclass
