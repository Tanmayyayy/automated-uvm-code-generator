`define uvm_object_utils(T) \
    typedef uvm_registry #(T) type_id;
`define uvm_component_utils(T) \
    typedef uvm_registry #(T) type_id;
`define uvm_info(ID, MSG, LEVEL) $display(ID, MSG, LEVEL);
`define uvm_error(ID, MSG) $error(ID, MSG);
`define uvm_fatal(ID, MSG) $error(ID, MSG);
