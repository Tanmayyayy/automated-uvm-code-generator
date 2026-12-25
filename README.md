# Automated UVM Code Generator

A tool that reads a SystemVerilog module and generates a UVM testbench for it.

Status: early development. The first step is a hand-written testbench for a
small FIFO, which will be the reference for the generator templates.

## Plan

1. Reference UVM testbench for a synchronous FIFO
2. Python parser that reads a module's ports and parameters, plus a config file
3. Templates that generate the testbench and keep hand-written edits when it is
   generated again
4. Automated Vivado simulation runs with a report
5. Bug injection to measure how well a testbench catches design errors
6. Tcl/Tk GUI
