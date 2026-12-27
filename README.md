# Automated UVM Code Generator

A tool that reads a SystemVerilog module and generates a UVM testbench for it.

It runs the tests in Vivado or Verilator, puts bugs into a copy of the design to
measure how well the tests catch them, and has a GUI for all of this.

![Scoring a testbench with injected bugs](docs/gui-bugs.png)

## Install

Needs Python 3.10 or later, and Vivado or Verilator to run the tests.

On Linux:

```
git clone https://github.com/Tanmayyayy/automated-uvm-code-generator.git
cd automated-uvm-code-generator
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

On Windows, use `py -m venv .venv` and `.venv\Scripts\activate` instead. To only run
testbenches that already exist, nothing has to be installed: see `run_tests.bat` below.

## Use the GUI

```
uvmgen gui
```

The tabs follow the normal order: read the RTL and check the config, generate the
testbench, run the tests, and score them with injected bugs. The window stays usable
during a run, and Stop also stops the simulator. The log shows every command that
the GUI runs, so each step can be repeated in a terminal.

![Running the tests of the FIFO](docs/gui-tests.png)

The GUI is a Tcl/Tk script, `uvmgen/gui.tcl`, and needs this:

- **Windows:** start `gui.bat`. Python from python.org or the Microsoft Store includes
  Tcl/Tk. Running and scoring need nothing else. For the other steps, the window offers to install the
  three Python packages if they are missing, which needs Python 3.10 or later.
- **Linux:** `sudo apt install tk`, or the same package of another distribution.

The rest of this page shows the same steps as commands.

## Read a module

```
uvmgen parse examples/sync_fifo/rtl/sync_fifo.sv -o sync_fifo.yaml
```

The config file can have any place. The later steps put their folders next to it. This
writes a config file with the module's parameters, ports, clock and reset:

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
are wrong. `uvmgen set` changes one setting, such as `--period 5` or `--param DEPTH=8`.
Then check the file against the RTL, now or after the RTL changes:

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
uvmgen run examples/sync_fifo/uvm examples/alu/uvm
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
run_tests.bat examples\sync_fifo\uvm examples\alu\uvm
```

**Verilator** needs version 5.055 or a similar recent one, the solver `z3` for random
values with constraints, and the UVM source. Both programs are in the
[OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build):

```
git clone https://github.com/accellera-official/uvm-core
uvmgen run examples/alu/uvm --simulator verilator --uvm uvm-core
```

Verilator has no X values, so it can't report `INCOMPLETE`. A testbench without a
model usually fails there instead.

## Inject bugs to test the testbench

Passing tests don't show that a testbench would notice a mistake. These two
commands make small mistakes in a copy of the design and count how many of them
the tests catch:

```
uvmgen inject examples/alu/alu.yaml
uvmgen score examples/alu
```

`inject` only reads the original files. It writes a copy of the design and its
testbench to a `bugs` folder next to the config. All bugs are in that one copy, and
the simulation chooses one when it starts, so the design is compiled only once:

```systemverilog
assign wr_accept = (uvmgen_bug == 5 ? (!(!(wr_en))) : (wr_en && !full));
```

| Kind of bug | Example |
|---|---|
| Wrong operator | `==` becomes `!=`, `<` becomes `<=`, `+` becomes `-`, `>>>` becomes `>>` |
| Forgotten condition | `wr_en && !full` becomes `wr_en` |
| Forgotten inversion | `~b` becomes `b` |
| Swapped branches | `if (a)` becomes `if (!(a))`, `s ? a : b` becomes `s ? b : a` |
| Wrong constant | `DEPTH - 1` becomes `DEPTH - 2`, `'0` becomes `'1` |
| Missing assignment | `count <= count + 1` is removed |

Only `assign` and `always` code that the design really uses is changed. Functions,
packages, `initial` blocks and code that comes from a macro are not.

`score` first runs the tests without a bug, because they have to pass. Then it runs
them on each bug until one fails, and writes `score.html` and `score.json` to
`uvm_report`. Bugs that no test caught come first. Each of them is one of two things:

- **A gap in the testbench.** Add a test or a check.
- **A change that makes no difference from outside**, such as a value in a branch
  that can't be reached. No test can catch it. The tool can't decide this for you,
  so it counts as missed until you list it in `NAME.no_effect.yaml`, next to
  `NAME.yaml`, with a reason:

  ```yaml
  - bug: f856369e
    reason: "The enum has 8 values and all are listed, so default is never used."
  ```

  `uvmgen mark examples/alu/alu.yaml f856369e --reason "..."` writes such an entry.
  Run `inject` again after that. The report shows these bugs with their reasons and
  leaves them out of the score. They still run, and the tool warns if a test does
  catch one. A mark stops working when its line of code changes.

| Option of `score` | Meaning |
|---|---|
| `--every-test` | Run all tests on each bug, to see which test catches what |
| `--jobs 4` | Run 4 bugs at the same time (Verilator only) |
| `--sample 100` | Run only 100 bugs, for a large design |
| `--bug KEY` | Run only this bug |
| `--min-score 90` | Exit with 1 if the score is lower |

`--test`, `--seeds`, `--simulator` and the other options of `run` work here too. On
Windows, run `inject` where the packages are installed, and then
`run_tests.bat score examples\alu` next to Vivado.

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

Bug injection with all tests and one seed, with the same scores in Vivado 2024.1 and
Verilator 5.055:

| Design | Bugs | Caught | Marked as having no effect |
|---|---|---|---|
| FIFO | 45 | 45 of 45 | 0 |
| ALU | 52 | 51 of 51 | 1, in a branch that can't be reached |

A write to a full FIFO is the hardest one. In Verilator only the hand-written
`sync_fifo_balance_test` catches it. In Vivado the random test does too, but late and
only because its traffic happens to fill the FIFO. The smoke tests alone catch 36 to
44 bugs, depending on the design and the simulator.

## Tests

```
pytest
```

The tests that open the GUI need a display, and are skipped without one.

## Limits

- One clock and one reset per design. No `inout` ports, interface ports or parameters
  without a default value.
- The model, the corner-case sequences and extra assertions are written by hand. A port
  list doesn't contain them.
- Bug injection doesn't change functions, packages, port connections or macros.
- The coverage of several tests is not merged.
