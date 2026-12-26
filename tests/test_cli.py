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
