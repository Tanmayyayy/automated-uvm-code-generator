// One clock cycle on the DUT pins.
// Sequences randomize the inputs. The monitor fills in every field.
class sync_fifo_seq_item extends uvm_sequence_item;
    `uvm_object_utils(sync_fifo_seq_item)

    // DUT inputs
    rand bit                  wr_en;
    rand bit [DATA_WIDTH-1:0] wr_data;
    rand bit                  rd_en;

    // Sampled by the monitor. These are four-state so that X is not lost.
    logic                   rst_n;
    logic [DATA_WIDTH-1:0]  rd_data;
    logic                   full;
    logic                   empty;
    logic [COUNT_WIDTH-1:0] count;

    function new(string name = "sync_fifo_seq_item");
        super.new(name);
    endfunction

    virtual function string convert2string();
        return $sformatf(
            "rst_n=%0b wr_en=%0b wr_data=0x%0h rd_en=%0b | rd_data=0x%0h full=%0b empty=%0b count=%0d",
            rst_n, wr_en, wr_data, rd_en, rd_data, full, empty, count);
    endfunction

endclass
