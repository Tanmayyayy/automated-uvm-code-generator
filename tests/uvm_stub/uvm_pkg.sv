// Just enough of UVM to type-check generated testbenches without a simulator.
package uvm_pkg;

    typedef enum { UVM_NONE, UVM_LOW, UVM_HIGH } uvm_verbosity;
    typedef enum { UVM_INFO, UVM_WARNING, UVM_ERROR, UVM_FATAL } uvm_severity;
    typedef enum { UVM_PASSIVE, UVM_ACTIVE } uvm_active_passive_enum;

    typedef class uvm_component;

    class uvm_registry #(type T = int);
        static function T create(string name, uvm_component parent = null);
            return null;
        endfunction
    endclass

    class uvm_object;
        function new(string name = "");
        endfunction
        virtual function string convert2string();
            return "";
        endfunction
    endclass

    class uvm_phase extends uvm_object;
        function void raise_objection(uvm_object who);
        endfunction
        function void drop_objection(uvm_object who);
        endfunction
    endclass

    class uvm_component extends uvm_object;
        function new(string name, uvm_component parent);
            super.new(name);
        endfunction
        virtual function void build_phase(uvm_phase phase);
        endfunction
        virtual function void connect_phase(uvm_phase phase);
        endfunction
        virtual task run_phase(uvm_phase phase);
        endtask
        virtual function void check_phase(uvm_phase phase);
        endfunction
        virtual function void report_phase(uvm_phase phase);
        endfunction
    endclass

    class uvm_sequence_item extends uvm_object;
        function new(string name = "");
            super.new(name);
        endfunction
    endclass

    class uvm_port #(type T = int);
        function new(string name = "", uvm_component parent = null);
        endfunction
        function void connect(uvm_port #(T) other);
        endfunction
        function void write(T t);
        endfunction
        task try_next_item(output T t);
        endtask
        function void item_done();
        endfunction
    endclass

    class uvm_analysis_port #(type T = int) extends uvm_port #(T);
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
    endclass

    class uvm_sequencer #(type T = int) extends uvm_component;
        typedef uvm_registry #(uvm_sequencer #(T)) type_id;
        uvm_port #(T) seq_item_export;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
    endclass

    class uvm_sequence #(type T = int) extends uvm_sequence_item;
        T req;
        function new(string name = "");
            super.new(name);
        endfunction
        virtual task body();
        endtask
        task start_item(T item);
        endtask
        task finish_item(T item);
        endtask
        task start(uvm_component sequencer);
        endtask
    endclass

    class uvm_driver #(type T = int) extends uvm_component;
        T req;
        uvm_port #(T) seq_item_port;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
    endclass

    class uvm_monitor extends uvm_component;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
    endclass

    virtual class uvm_subscriber #(type T = int) extends uvm_component;
        uvm_port #(T) analysis_export;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
        pure virtual function void write(T t);
    endclass

    class uvm_agent extends uvm_component;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
        function uvm_active_passive_enum get_is_active();
            return UVM_ACTIVE;
        endfunction
    endclass

    class uvm_env extends uvm_component;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
    endclass

    class uvm_test extends uvm_component;
        function new(string name, uvm_component parent);
            super.new(name, parent);
        endfunction
    endclass

    class uvm_config_db #(type T = int);
        static function void set(uvm_component c, string path, string name, T value);
        endfunction
        static function bit get(uvm_component c, string path, string name, inout T value);
            return 1;
        endfunction
    endclass

    class uvm_report_server;
        static function uvm_report_server get_server();
            return null;
        endfunction
        function int get_severity_count(uvm_severity severity);
            return 0;
        endfunction
    endclass

    task run_test(string name = "");
    endtask

endpackage
