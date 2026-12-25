// Base sequence: sends num_items items with fully random inputs.
class sync_fifo_base_seq extends uvm_sequence #(sync_fifo_seq_item);
    `uvm_object_utils(sync_fifo_base_seq)

    int unsigned num_items = 20;

    function new(string name = "sync_fifo_base_seq");
        super.new(name);
    endfunction

    virtual task body();
        repeat (num_items) begin
            req = sync_fifo_seq_item::type_id::create("req");
            start_item(req);
            randomize_item();
            finish_item(req);
        end
    endtask

    // Child sequences override this to shape the traffic.
    virtual function void randomize_item();
        if (!req.randomize())
            `uvm_fatal("RAND", "Could not randomize the item")
    endfunction

endclass

// Writes only. More items than DEPTH also tests writes to a full FIFO.
class sync_fifo_write_seq extends sync_fifo_base_seq;
    `uvm_object_utils(sync_fifo_write_seq)

    function new(string name = "sync_fifo_write_seq");
        super.new(name);
    endfunction

    virtual function void randomize_item();
        if (!req.randomize() with { wr_en == 1; rd_en == 0; })
            `uvm_fatal("RAND", "Could not randomize the item")
    endfunction

endclass

// Reads only. More items than are stored also tests reads from an empty FIFO.
class sync_fifo_read_seq extends sync_fifo_base_seq;
    `uvm_object_utils(sync_fifo_read_seq)

    function new(string name = "sync_fifo_read_seq");
        super.new(name);
    endfunction

    virtual function void randomize_item();
        if (!req.randomize() with { wr_en == 0; rd_en == 1; })
            `uvm_fatal("RAND", "Could not randomize the item")
    endfunction

endclass

// Random traffic with a chosen balance. The weights are out of 10.
class sync_fifo_weighted_seq extends sync_fifo_base_seq;
    `uvm_object_utils(sync_fifo_weighted_seq)

    int unsigned wr_weight = 5;
    int unsigned rd_weight = 5;

    function new(string name = "sync_fifo_weighted_seq");
        super.new(name);
    endfunction

    virtual function void randomize_item();
        if (!req.randomize() with {
                wr_en dist { 1 := wr_weight, 0 := 10 - wr_weight };
                rd_en dist { 1 := rd_weight, 0 := 10 - rd_weight };
            })
            `uvm_fatal("RAND", "Could not randomize the item")
    endfunction

endclass
