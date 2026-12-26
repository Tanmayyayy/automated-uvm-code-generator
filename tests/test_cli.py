from pathlib import Path

import pytest

from uvmgen.cli import main

EXAMPLES = Path(__file__).parent.parent / "examples"
RTL = "module m #(parameter int N = 4) (input logic clk, input logic [N-1:0] a); endmodule"


@pytest.fixture
def dut(tmp_path):
    (tmp_path / "rtl").mkdir()
    path = tmp_path / "rtl" / "m.sv"
    path.write_text(RTL)
    return path


def test_parse_then_check(dut, tmp_path):
    config = tmp_path / "m.yaml"
    assert main(["parse", str(dut), "-o", str(config)]) == 0
    assert '"rtl/m.sv"' in config.read_text()
    assert main(["check", str(config)]) == 0


def test_parse_keeps_an_edited_config(dut, tmp_path, capsys):
    config = tmp_path / "m.yaml"
    config.write_text("my edits")
    assert main(["parse", str(dut), "-o", str(config)]) == 1
    assert config.read_text() == "my edits"
    assert "--force" in capsys.readouterr().err
    assert main(["parse", str(dut), "-o", str(config), "--force"]) == 0


def test_check_finds_rtl_changes(dut, tmp_path, capsys):
    config = tmp_path / "m.yaml"
    main(["parse", str(dut), "-o", str(config)])
    dut.write_text(RTL.replace("a);", "a, output logic full);").replace("[N-1:0]", "[N:0]"))
    assert main(["check", str(config)]) == 1
    err = capsys.readouterr().err
    assert "port full is in the RTL but not in the config" in err
    assert "port a is different in the RTL" in err


def test_check_accepts_another_parameter_value(dut, tmp_path):
    config = tmp_path / "m.yaml"
    main(["parse", str(dut), "-o", str(config)])
    config.write_text(config.read_text().replace("value: 4", "value: 9"))
    assert main(["check", str(config)]) == 0


@pytest.mark.parametrize("name", ["sync_fifo", "alu"])
def test_example_configs_match_their_rtl(name):
    assert main(["check", str(EXAMPLES / name / f"{name}.yaml")]) == 0


def test_new_port_keeps_the_settings_and_the_code(dut, tmp_path, capsys):
    """The whole point of the tool: change the RTL and lose nothing."""
    config = tmp_path / "m.yaml"
    main(["parse", str(dut), "-o", str(config)])
    config.write_text(config.read_text().replace("value: 4", "value: 9")
                      .replace("period_ns: 10", "period_ns: 4"))
    assert main(["generate", str(config)]) == 0
    tests = tmp_path / "uvm/tb/m_test_lib.svh"
    tests.write_text(tests.read_text().replace(
        "// uvmgen user begin: tests\n", "// uvmgen user begin: tests\n// my test\n"))

    dut.write_text(RTL.replace("a);", "a, output logic full);"))
    assert main(["generate", str(config)]) == 1
    assert "uvmgen update" in capsys.readouterr().err
    assert main(["update", str(config)]) == 0
    assert "port full is in the RTL" in capsys.readouterr().out
    assert "value: 9" in config.read_text() and "period_ns: 4" in config.read_text()

    assert main(["generate", str(config)]) == 0
    assert "kept your code in tb/m_test_lib.svh: tests" in capsys.readouterr().out
    assert "// my test\n" in tests.read_text()
    assert "expected.full" in (tmp_path / "uvm/tb/m_scoreboard.svh").read_text()


def test_update_keeps_a_corrected_clock_and_replaces_a_removed_one(dut, tmp_path):
    config = tmp_path / "m.yaml"
    dut.write_text("module m(input logic clk, tick, d); endmodule")
    main(["parse", str(dut), "-o", str(config)])
    config.write_text(config.read_text().replace("port: clk", "port: tick"))
    dut.write_text("module m(input logic clk, tick, d, e); endmodule")
    main(["update", str(config)])
    assert "port: tick" in config.read_text()
    dut.write_text("module m(input logic clk, d, e); endmodule")
    main(["update", str(config)])
    assert "port: clk" in config.read_text()


def test_update_without_changes_leaves_the_file_alone(dut, tmp_path):
    config = tmp_path / "m.yaml"
    main(["parse", str(dut), "-o", str(config)])
    config.write_text(config.read_text() + "# my comment\n")
    assert main(["update", str(config)]) == 0
    assert "# my comment" in config.read_text()


def test_warns_when_the_reset_style_changed(dut, tmp_path, capsys):
    config = tmp_path / "m.yaml"
    rtl = ("module m(input logic clk, rst_n, d, output logic q);"
           " always_ff @(posedge clk{}) q <= d; endmodule")
    dut.write_text(rtl.format(" or negedge rst_n"))
    main(["parse", str(dut), "-o", str(config)])
    assert main(["check", str(config)]) == 0
    assert capsys.readouterr().err == ""
    dut.write_text(rtl.format(""))
    assert main(["check", str(config)]) == 0
    assert "looks like synchronous, active low" in capsys.readouterr().err
