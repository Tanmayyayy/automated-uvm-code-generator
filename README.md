# Automated UVM Code Generator

A tool that reads a SystemVerilog module and generates a UVM testbench for it.

Status: early development. The reference testbench and the parser work. The
templates that generate the testbench are next.

## Install

Needs Python 3.10 or later.

```
python -m venv .venv
.venv/bin/pip install -e ".[dev]"      # Windows: .venv\Scripts\pip
```

## Read a module

```
uvmgen parse examples/sync_fifo/rtl/sync_fifo.sv -o sync_fifo.yaml
```

This writes a config file with the module's parameters, ports, clock and reset:

```yaml
clock:
  port: clk  # the RTL uses posedge clk
  period_ns: 10

parameters:
  - {name: DEPTH, type: int, value: 16}

ports:
  - {name: count, direction: output, type: "logic [$clog2(DEPTH+1)-1:0]"}  # 5 bits
```

The clock and the reset are guesses, so check them and edit the file if they
are wrong. Then check the file against the RTL, now or after the RTL changes:

```
uvmgen check sync_fifo.yaml
```

List packages before the modules that use them, and use `--module` if the files
have more than one top module. Interface ports, `inout` ports and designs with
several clocks are not supported yet.

## Examples

| Design | What it shows |
|---|---|
| `examples/sync_fifo` | One clock, a reset and parameters. Has a complete hand-written UVM testbench |
| `examples/alu` | Combinational, with an enum from a package as an input |

The FIFO testbench runs in the Vivado 2024.1 simulator. Call `settings64.bat`,
then `examples\sync_fifo\sim\run.bat sync_fifo_random_test`. It passes on the
FIFO with depths 16 and 5, reaches 100% functional coverage with the random
test, and catches four bugs that were added to the FIFO on purpose.

## Tests

```
.venv/bin/pytest
```

## Plan

1. Reference UVM testbench for a synchronous FIFO (done)
2. Python parser that reads a module's ports and parameters, plus a config file
   (done)
3. Templates that generate the testbench and keep hand-written edits when it is
   generated again
4. Automated Vivado simulation runs with a report
5. Bug injection to measure how well a testbench catches design errors
6. Tcl/Tk GUI
