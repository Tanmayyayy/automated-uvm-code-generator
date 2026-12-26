# Automated UVM Code Generator

A tool that reads a SystemVerilog module and generates a UVM testbench for it.

Status: in development. The parser, the testbench templates and the automatic
simulation runs work. Bug injection is next.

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

## Generate the testbench

```
uvmgen generate sync_fifo.yaml
```

This writes a complete UVM testbench to a `uvm` folder next to the config:

| Generated and ready to run | Written by you |
|---|---|
| Interface, sequence item, driver, monitor, agent, environment, top | The model: what the design should do |
| Smoke and random tests, and a reset test if there is a reset | Sequences and tests for corner cases |
| X checks on the outputs, and a coverpoint for most ports | Other assertions, bins and crosses |
| File list and a run script for the Vivado simulator | |

A port list doesn't say how a design behaves, so the scoreboard starts without a
model. Until every output has an expected value, tests end with `TEST INCOMPLETE`
and the names of the outputs that were not checked. They don't pass.

Your code goes between these lines:

```systemverilog
// uvmgen user begin: predict
expected.full = (model_q.size() == DEPTH);
// uvmgen user end
```

## Run the tests and get a report

```
uvmgen run examples/sync_fifo examples/alu
```

This compiles each testbench once, runs all its tests, and writes `report.html`
and `results.json` to `uvm_report`. For each test the report has the verdict, the
functional coverage, the first error and a link to the log.

| Option | Meaning |
|---|---|
| `--test smoke` | Run only this test. Can be repeated |
| `--seeds 5` | Run each test with 5 random seeds |
| `--jobs 4` | Run 4 testbenches at the same time |
| `--simulator verilator` | Choose the simulator. By default it uses Vivado if it finds it |

| Verdict | Meaning | Exit code |
|---|---|---|
| `PASSED` | No errors, and every output was checked | 0 |
| `INCOMPLETE` | An output has no expected value yet | 3 |
| `FAILED` | The scoreboard or an assertion found an error | 1 |
| `ERROR`, `TIMEOUT` | It did not compile, crashed, or took too long | 1 |

**Vivado** is found in its usual folder, or with `--vivado FOLDER`. On Windows,
`run_tests.bat` does the same as `uvmgen run` and needs no installed packages:

```
run_tests.bat examples\sync_fifo examples\alu
```

**Verilator** needs version 5.055 or a similar recent one, and the UVM source:

```
git clone https://github.com/accellera-official/uvm-core
uvmgen run examples/alu --simulator verilator --uvm uvm-core
```

Verilator has no X values, so it can't report `INCOMPLETE`. A testbench without a
model usually fails there instead.

## When the RTL changes

```
uvmgen update sync_fifo.yaml
uvmgen generate sync_fifo.yaml
```

`update` brings new and changed ports into the config and keeps your settings.
`generate` replaces the generated code and keeps the user regions. If you edited
a file outside them, it stops before writing anything. `--force` replaces such a
file after saving a `.bak` copy.

Keep the `.uvmgen.json` file in version control. It is how the tool recognises
your edits.

## Examples

| Design | What it shows |
|---|---|
| `examples/sync_fifo` | One clock, a reset and parameters. `tb` is the hand-written reference, `uvm` is generated, with a queue as the model |
| `examples/alu` | Combinational, with an enum from a package as an input |

The hand-written FIFO testbench was run in Vivado 2024.1. It passes on the FIFO
with depths 16 and 5, reaches 100% functional coverage with the random test, and
catches four bugs that were added to the FIFO on purpose.

The generated testbenches were run in Vivado 2024.1 and Verilator 5.055. They pass
on the correct designs, and catch four bugs in the FIFO and three in the ALU. One
FIFO bug, a write to a full FIFO, is caught reliably only by the hand-written
`sync_fifo_balance_test`: the generated random test rarely fills the FIFO.

## Tests

```
.venv/bin/pytest
```

## Plan

1. Reference UVM testbench for a synchronous FIFO (done)
2. Python parser that reads a module's ports and parameters, plus a config file
   (done)
3. Templates that generate the testbench and keep hand-written edits when it is
   generated again (done)
4. Automated simulation runs with a report (done)
5. Bug injection to measure how well a testbench catches design errors
6. Tcl/Tk GUI
