import pytest

from uvmgen.config import Config, ConfigError, Parameter, Port, from_yaml, to_yaml


def example():
    return Config(
        module="m",
        files=["rtl/my file.sv"],
        imports=["p::*"],
        clock="clk",
        clock_period_ns=2.5,
        reset="on",
        reset_active="high",
        reset_async=True,
        parameters=[Parameter("N", "8", "int"), Parameter("INIT", "8'hFF"),
                    Parameter("OCT", "010"), Parameter("S", '"a, b"', "string"),
                    Parameter("AW", "$clog2(N)", "int", local=True)],
        ports=[Port("clk", "input", "logic"), Port("on", "input", "logic"),
               Port("y", "output", "logic [N-1:0]", "[4]")])


def test_round_trip():
    # `on`, `y` and 010 are here because YAML would read them as other values.
    config = example()
    assert from_yaml(to_yaml(config, {"clock": "note", "port y": "8 bits"})) == config


def test_inputs_leave_out_clock_and_reset():
    config = example()
    config.reset = None
    assert [p.name for p in config.inputs] == ["on"]


@pytest.mark.parametrize("old, new, message", [
    ("port: clk", "port: clock", "clock is not an input"),
    ("port: clk", "port: y", "y is not an input"),
    ("port: clk", 'port: "on"', "both on"),
    ("active: high", "active: hi", "low or high"),
    ("async: true", "async: 1", "true or false"),
    ("period_ns: 2.5", "period_ns: 0", "above 0"),
    ("period_ns: 2.5", "period: 5", "missing period_ns"),
    ("module: m", "modul: m", "missing module"),
    ("name: N,", "nam: N,", "missing name"),
    ("name: clk, direction: input", "name: clk, direction: in", "input or output"),
    ("name: clk, direction", "name: on, direction", "expected text, got True"),
    ("name: INIT", "name: N", "listed twice"),
    ("value: 8}", "value: 8, width: 3}", "unknown setting width"),
    ("value: 8}", "value: 8", "not valid YAML"),
])
def test_mistakes_are_explained(old, new, message):
    text = to_yaml(example())
    assert old in text
    with pytest.raises(ConfigError, match=message):
        from_yaml(text.replace(old, new, 1))


def test_empty_file():
    with pytest.raises(ConfigError, match="expected"):
        from_yaml("")
