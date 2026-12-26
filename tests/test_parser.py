from pathlib import Path

import pytest

from uvmgen.config import Parameter, Port
from uvmgen.sv_parser import ParseError, parse

EXAMPLES = Path(__file__).parent.parent / "examples"


@pytest.fixture
def read(tmp_path):
    """Parse SystemVerilog given as text."""
    def run(text, module=None):
        path = tmp_path / "dut.sv"
        path.write_text(text)
        return parse([path], module)
    return run


def test_fifo():
    result = parse([EXAMPLES / "sync_fifo/rtl/sync_fifo.sv"])
    c = result.config
    assert c.module == "sync_fifo"
    assert c.parameters == [Parameter("DATA_WIDTH", "8", "int"), Parameter("DEPTH", "16", "int")]
    assert [p.name for p in c.inputs] == ["wr_en", "wr_data", "rd_en"]
    assert [p.name for p in c.outputs] == ["rd_data", "full", "empty", "count"]
    assert c.ports[-1] == Port("count", "output", "logic [$clog2(DEPTH+1)-1:0]")
    assert result.notes["port count"] == "5 bits"
    assert (c.clock, c.reset, c.reset_active, c.reset_async) == ("clk", "rst_n", "low", True)
    assert result.warnings == []


def test_alu_has_no_clock_and_uses_a_package_type():
    rtl = EXAMPLES / "alu/rtl"
    c = parse([rtl / "alu_pkg.sv", rtl / "alu.sv"]).config
    assert c.clock is None and c.reset is None
    assert c.imports == ["alu_pkg::*"]
    assert [p.name for p in c.inputs] == ["op", "a", "b"]
    assert [p.name for p in c.outputs] == ["result", "zero", "carry", "overflow"]
    assert c.ports[0].type == "alu_op_t"
    assert c.ports[2].type == "logic [WIDTH-1:0]"


def test_port_styles(read):
    result = read("""
        `define W 4
        package p; typedef enum logic [1:0] {A, B} op_t; endpackage
        import p::op_t;
        module m #(parameter N = 8) (
            input wire ena,          // enable, active high
            input [`W-1:0] a, b,     /* two, ports */
            input signed [N-1:0] /* odd place */ s,
            output reg [N-1:0] q,
            input op_t op,
            input logic [7:0] table_in [4][2]
        );
        endmodule""")
    assert result.config.ports == [
        Port("ena", "input", "logic"),
        Port("a", "input", "logic [4-1:0]"),
        Port("b", "input", "logic [4-1:0]"),
        Port("s", "input", "logic signed [N-1:0]"),
        Port("q", "output", "reg [N-1:0]"),
        Port("op", "input", "op_t"),
        Port("table_in", "input", "logic [7:0]", "[4] [2]"),
    ]
    assert result.config.parameters == [Parameter("N", "8")]
    assert result.config.imports == ["p::op_t"]
    assert result.notes["port table_in"] == "8 bits each"


def test_verilog_1995_style(read):
    c = read("""
        module m(x, y);
            parameter K = 3;
            input [K-1:0] x;
            output y;
            reg y;
        endmodule""").config
    assert c.ports == [Port("x", "input", "logic [K-1:0]"), Port("y", "output", "reg")]
    assert c.parameters == [Parameter("K", "3")]


def test_keeps_only_the_localparams_that_ports_need(read):
    c = read("""
        module m #(
            parameter  int DEPTH = 16,
            localparam int AW    = $clog2(DEPTH),
            localparam int LAST  = AW - 1
        ) (input logic [LAST:0] addr);
            localparam int INTERNAL = 3;
        endmodule""").config
    assert [(p.name, p.local) for p in c.parameters] == [
        ("DEPTH", False), ("AW", True), ("LAST", True)]


def test_type_parameter(read):
    c = read("module m #(parameter type T = logic [3:0]) (input T d); endmodule").config
    assert c.parameters == [Parameter("T", "logic [3:0]", "type")]
    assert c.ports[0].type == "T"


CLOCKED = "module m(input logic {ports}, d, output logic q); always_ff @({edges}) q <= d; endmodule"


@pytest.mark.parametrize("ports, edges, expected", [
    ("clk, rst", "posedge clk or posedge rst", ("clk", "rst", "high")),
    ("clk, rst_n", "posedge clk", ("clk", "rst_n", "low")),        # synchronous reset
    ("clk, reset", "posedge clk", ("clk", "reset", "high")),
    ("aclk, aresetn", "posedge aclk", ("aclk", "aresetn", "low")),
    ("clk_i, rst_ni", "posedge clk_i or negedge rst_ni", ("clk_i", "rst_ni", "low")),
    ("clk, clear_b", "posedge clk or negedge clear_b", ("clk", "clear_b", "low")),
    ("tick, go", "posedge tick", ("tick", None, "low")),           # found by use only
    ("clk_en, clk", "posedge clk", ("clk", None, "low")),
    ("clk, rst", "posedge clk or negedge rst", ("clk", "rst", "low")),   # use beats name
])
def test_clock_and_reset(read, ports, edges, expected):
    c = read(CLOCKED.format(ports=ports, edges=edges)).config
    assert (c.clock, c.reset, c.reset_active) == expected


def test_reset_outside_the_edge_list_is_synchronous(read):
    c = read(CLOCKED.format(ports="clk, rst_n", edges="posedge clk")).config
    assert not c.reset_async


def test_second_clock_gives_a_warning(read):
    result = read("""
        module m(input logic wr_clk, rd_clk, d, output logic q, r);
            always_ff @(posedge wr_clk) q <= d;
            always_ff @(posedge rd_clk) r <= d;
        endmodule""")
    assert result.config.clock == "wr_clk"
    assert "rd_clk" in result.warnings[0]


def test_missing_submodule_is_only_a_warning(read):
    result = read("module m(input logic a); other u (.x(a)); endmodule")
    assert "other" in result.warnings[0]


def test_accepts_loose_verilog(read):
    # Signals used before their declaration, and only one module with a timescale.
    c = read("""
        module child(input a); endmodule
        `timescale 1ns/1ps
        module m(input clk, output y);
            assign y = late;
            wire late = clk;
            child u (.a(late));
        endmodule""").config
    assert c.module == "m"


def test_picks_the_top_module(read):
    text = """module child(input logic a); endmodule
              module parent(input logic b); child u (.a(b)); endmodule"""
    assert read(text).config.module == "parent"
    assert read(text, "child").config.module == "child"


@pytest.mark.parametrize("text, module, message", [
    ("module m(input logic a) endmodule", None, "dut.sv:1: expected ';'"),
    ("module m(input logic [W-1:0] a); endmodule", None, "W"),
    ("module a(input x); endmodule module b(input x); endmodule", None, "--module: a, b"),
    ("module a(input x); endmodule", "zz", "zz was not found"),
    ("module m #(parameter int N) (input [N:0] x); endmodule", None, "no default"),
    ("module m(inout wire x); endmodule", None, "only input and output"),
    ("interface i; endinterface module m(i x); endmodule", None, "not supported"),
    ("module m(input .e(x)); logic x; endmodule", None, "renamed"),
    ("module m; endmodule", None, "no ports"),
    ("package p; endpackage", None, "no module"),
])
def test_errors(read, text, module, message):
    with pytest.raises(ParseError, match=message):
        read(text, module)


def test_missing_file():
    with pytest.raises(ParseError, match="not found"):
        parse([Path("nothing.sv")])
