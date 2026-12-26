from dataclasses import replace
from pathlib import Path

import pyslang
import pytest

from uvmgen.config import Config, Parameter, Port, load
from uvmgen.generator import render, rtl_paths
from uvmgen.regions import split, write_files

EXAMPLES = Path(__file__).parent.parent / "examples"
STUB = Path(__file__).parent / "uvm_stub"


def config(**changes):
    settings = dict(
        module="m", files=["m.sv"], clock="clk", reset="rst",
        ports=[Port("clk", "input", "logic"), Port("rst", "input", "logic"),
               Port("a", "input", "logic [N-1:0]"), Port("en", "input", "logic"),
               Port("q", "output", "logic [N-1:0]")],
        parameters=[Parameter("N", "4", "int"), Parameter("L", "N-1", "int", local=True)])
    return Config(**(settings | changes))


VARIANTS = {
    "async low": config(reset_async=True),
    "sync high": config(reset_active="high"),
    "no reset": config(reset=None),
    "no clock": config(clock=None, reset=None),
    "no parameters": config(parameters=[]),
    "only a clock": config(reset=None, ports=[Port("clk", "input", "logic"),
                                              Port("q", "output", "logic")]),
    "types": config(imports=["p::*"], ports=[
        Port("clk", "input", "logic"), Port("rst", "input", "logic"),
        Port("op", "input", "p::op_t"), Port("s", "input", "logic signed [7:0]"),
        Port("n", "input", "int"), Port("mem", "input", "logic [7:0]", "[4] [2]"),
        Port("out", "output", "bit [3:0]"), Port("arr", "output", "logic", "[3]")]),
}


def type_errors(sources, top):
    """Compile a testbench against a small stand-in for UVM."""
    from pyslang import driver
    d = driver.Driver()
    d.addStandardArgs()
    options = ["slang", "-I", str(STUB), "--timescale", "1ns/1ps", "--top", top, *sources]
    assert d.parseCommandLine(" ".join(f'"{o}"' for o in options)) and d.processOptions()
    assert d.parseAllSources()
    manager = d.sourceManager
    engine = pyslang.DiagnosticEngine(manager)
    return [f"{Path(manager.getFileName(e.location)).name}:"
            f"{manager.getLineNumber(e.location)}: {engine.formatMessage(e)}"
            for e in d.createCompilation().getAllDiagnostics() if e.isError()]


def sources_in(files, folder):
    """The file list as absolute paths."""
    names = [line.strip('"') for line in files["sim/filelist.f"].splitlines()[1:]]
    return [str(STUB / "uvm_pkg.sv")] + [str((folder / "sim" / n).resolve()) for n in names]


@pytest.mark.parametrize("name", VARIANTS)
def test_output_compiles(name, tmp_path):
    c = VARIANTS[name]
    ports = ", ".join(f"{p.direction} {p.type} {p.name} {p.dims}" for p in c.ports)
    (tmp_path / "m.sv").write_text(f"""
        package p; typedef enum logic [1:0] {{A, B}} op_t; endpackage
        module m {"import p::*;" if c.imports else ""}
            #({"parameter int N = 4, localparam int L = N-1" if c.parameters else ""})
            ({ports}); endmodule""".replace("#()", ""))
    if not c.parameters:
        c = replace(c, ports=[replace(p, type=p.type.replace("N-1", "3")) for p in c.ports])
        (tmp_path / "m.sv").write_text((tmp_path / "m.sv").read_text().replace("N-1", "3"))
    files = render(c, rtl_paths(c, tmp_path, tmp_path / "uvm"))
    write_files(tmp_path / "uvm", files)
    assert type_errors(sources_in(files, tmp_path / "uvm"), "m_tb_top") == []


@pytest.mark.parametrize("name", ["sync_fifo", "alu"])
def test_examples_compile(name):
    folder = EXAMPLES / name / "uvm"
    files = {"sim/filelist.f": (folder / "sim/filelist.f").read_text()}
    assert type_errors(sources_in(files, folder), f"{name}_tb_top") == []


def test_reset_kinds():
    low = render(VARIANTS["async low"], [])
    assert "rst = 1'b1;" in low["tb/m_if.sv"]
    assert "reset_seen" not in low["tb/m_scoreboard.svh"]
    high = render(VARIANTS["sync high"], [])
    assert "rst = 1'b0;" in high["tb/m_if.sv"]
    assert "reset_seen" in high["tb/m_scoreboard.svh"]
    assert "reset" not in render(VARIANTS["no reset"], [])["tb/m_test_lib.svh"]


def test_design_without_a_clock_is_not_given_one():
    top = render(VARIANTS["no clock"], [])["tb/m_tb_top.sv"]
    assert "m_if dut_if (.tb_clk(tb_clk));" in top
    assert ".tb_clk(dut_if" not in top.replace(" ", "")


def test_localparams_are_declared_but_not_overridden():
    files = render(config(), [])
    assert "localparam int L = N-1;" in files["tb/m_params_pkg.sv"]
    assert ".N(N)" in files["tb/m_tb_top.sv"]
    assert ".L" not in files["tb/m_tb_top.sv"]


def test_types():
    files = render(VARIANTS["types"], [])
    item = " ".join(files["tb/m_seq_item.svh"].split())
    assert "rand p::op_t op;" in item
    assert "rand bit signed [7:0] s;" in item
    assert "rand logic [7:0] mem [4] [2];" in item
    assert "logic [3:0] out;" in item       # four-state, so X is visible
    assert "p::op_t'(0)" in files["tb/m_driver.svh"]
    assert "'{default: '0}" in files["tb/m_driver.svh"]
    assert "foreach (t.arr[i0])" in files["tb/m_scoreboard.svh"]


def test_rtl_paths_start_at_the_sim_folder(tmp_path):
    c = config(files=["rtl/m.sv", "../shared/p.sv"])
    assert rtl_paths(c, tmp_path / "x", tmp_path / "x/uvm") == [
        "../../rtl/m.sv", "../../../shared/p.sv"]


@pytest.mark.parametrize("name", ["sync_fifo", "alu"])
def test_examples_are_up_to_date(name):
    """The generated part of each example is what the templates give now."""
    folder = EXAMPLES / name
    c = load(folder / f"{name}.yaml")
    files = render(c, rtl_paths(c, folder, folder / "uvm"), f"{name}.yaml")
    for file, text in files.items():
        assert split((folder / "uvm" / file).read_text())[0] == split(text)[0], file
