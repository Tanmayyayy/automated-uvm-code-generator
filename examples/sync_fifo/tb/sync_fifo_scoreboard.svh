// Compares the DUT with a queue-based model on every clock cycle.
//
// Each item holds the pins just before a clock edge: the outputs show the
// current state, and the inputs decide the next one. So each item is checked
// against the model first, and then used to move the model forward.
class sync_fifo_scoreboard extends uvm_subscriber #(sync_fifo_seq_item);
    `uvm_component_utils(sync_fifo_scoreboard)

    // Reference model state
    bit [DATA_WIDTH-1:0] model_q[$];
    bit [DATA_WIDTH-1:0] model_rd_data;

    int unsigned num_cycles;
    int unsigned num_writes;
    int unsigned num_reads;

    function new(string name, uvm_component parent);
        super.new(name, parent);
    endfunction

    virtual function void write(sync_fifo_seq_item t);
        if (t.rst_n !== 1'b1) reset_model();
        check_outputs(t);
        if (t.rst_n === 1'b1) update_model(t);
        num_cycles++;
    endfunction

    virtual function void reset_model();
        model_q.delete();
        model_rd_data = '0;
    endfunction

    virtual function void check_outputs(sync_fifo_seq_item t);
        check_value("rd_data", t.rd_data, model_rd_data);
        check_value("full",    t.full,    model_q.size() == DEPTH);
        check_value("empty",   t.empty,   model_q.size() == 0);
        check_value("count",   t.count,   model_q.size());
    endfunction

    virtual function void update_model(sync_fifo_seq_item t);
        // Decide both before changing the queue: the DUT sees them together.
        bit wr_accept = t.wr_en && (model_q.size() < DEPTH);
        bit rd_accept = t.rd_en && (model_q.size() > 0);

        if (rd_accept) begin
            model_rd_data = model_q.pop_front();
            num_reads++;
        end
        if (wr_accept) begin
            model_q.push_back(t.wr_data);
            num_writes++;
        end
    endfunction

    virtual function void check_value(string signal, logic [63:0] actual, logic [63:0] expected);
        if (actual !== expected)
            `uvm_error("SCB", $sformatf("%s: expected 0x%0h, got 0x%0h", signal, expected, actual))
    endfunction

    virtual function void check_phase(uvm_phase phase);
        super.check_phase(phase);
        if (num_cycles == 0)
            `uvm_error("SCB", "No cycles were checked")
    endfunction

    virtual function void report_phase(uvm_phase phase);
        super.report_phase(phase);
        `uvm_info("SCB", $sformatf("Checked %0d cycles, %0d accepted writes, %0d accepted reads",
                                   num_cycles, num_writes, num_reads), UVM_LOW)
    endfunction

endclass
