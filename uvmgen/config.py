"""The config file: what the generator needs to know about a module.

The parser writes it, a person corrects it, and the templates read it.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class ConfigError(Exception):
    """The config file has a mistake that the person can fix."""


@dataclass
class Parameter:
    name: str
    value: str          # SystemVerilog expression, kept as text
    type: str = ""      # empty when the RTL gives no type
    local: bool = False  # a localparam: declared, but never overridden


@dataclass
class Port:
    name: str
    direction: str      # "input" or "output"
    type: str           # such as "logic [DATA_WIDTH-1:0]"
    dims: str = ""      # unpacked dimensions, such as "[4]"


@dataclass
class Config:
    module: str
    files: list[str]
    ports: list[Port]
    parameters: list[Parameter] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    clock: str | None = None
    clock_period_ns: float = 10
    reset: str | None = None
    reset_active: str = "low"
    reset_async: bool = False   # works without a clock edge

    @property
    def inputs(self) -> list[Port]:
        """Inputs that sequences drive, so not the clock or the reset."""
        special = (self.clock, self.reset)
        return [p for p in self.ports
                if p.direction == "input" and p.name not in special]

    @property
    def outputs(self) -> list[Port]:
        return [p for p in self.ports if p.direction == "output"]


# ---------------------------------------------------------------- writing

def _scalar(value) -> str:
    """Write one YAML value, with quotes only when it needs them."""
    text = str(value)
    # YAML reads a bare `on` as true and 010 as 8, so check that a plain word
    # comes back unchanged.
    if re.fullmatch(r"\w+", text) and str(yaml.safe_load(text)) == text:
        return text
    return json.dumps(text, ensure_ascii=False)


def _mapping(**items) -> str:
    return "{" + ", ".join(f"{k}: {_scalar(v)}" for k, v in items.items()) + "}"


def _list(key: str, lines: list[str]) -> list[str]:
    if not lines:
        return [f"{key}: []"]
    return [f"{key}:"] + [f"  - {line}" for line in lines]


def to_yaml(config: Config, notes: dict[str, str] | None = None) -> str:
    """Return the config as text. `notes` adds a comment after an entry."""
    notes = notes or {}

    def note(key):
        return f"  # {notes[key]}" if key in notes else ""

    out = [
        f"# Testbench settings for {config.module}.",
        "# Check the clock and the reset first: the RTL does not name them, so",
        "# they are guesses. Bit counts in comments use the default parameters.",
        "",
        f"module: {_scalar(config.module)}",
        "",
        "# Source files in compile order, relative to this file.",
        *_list("files", [_scalar(f) for f in config.files]),
        "",
        "# Packages that the port types need.",
        *_list("imports", [_scalar(i) for i in config.imports]),
        "",
        "# With port: null the testbench makes its own clock for timing only.",
        "clock:",
        f"  port: {_scalar(config.clock) if config.clock else 'null'}{note('clock')}",
        f"  period_ns: {config.clock_period_ns}",
        "",
        "reset:",
        f"  port: {_scalar(config.reset) if config.reset else 'null'}{note('reset')}",
        f"  active: {config.reset_active}",
        f"  async: {str(config.reset_async).lower()}",
        "",
        "# Change a value to test the module with other settings.",
    ]
    lines = []
    for p in config.parameters:
        items = {"name": p.name}
        if p.type:
            items["type"] = p.type
        items["value"] = p.value
        if p.local:
            items["local"] = "true"
        text = _mapping(**items)
        # `local` is a real boolean, so it must not be quoted.
        lines.append(text.replace('local: "true"', "local: true"))
    out += _list("parameters", lines)
    out += ["", "ports:"]
    for p in config.ports:
        items = {"name": p.name, "direction": p.direction, "type": p.type}
        if p.dims:
            items["dims"] = p.dims
        out.append(f"  - {_mapping(**items)}{note('port ' + p.name)}")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- reading

def _section(data, where: str, required: set, optional: set = frozenset()) -> dict:
    """Check that `data` is a mapping with the right keys."""
    if not isinstance(data, dict):
        raise ConfigError(f"{where}: expected 'key: value' entries")
    if missing := sorted(required - data.keys()):
        raise ConfigError(f"{where}: missing {', '.join(missing)}")
    if unknown := sorted(str(k) for k in data.keys() - required - optional):
        raise ConfigError(f"{where}: unknown setting {', '.join(unknown)}")
    return data


def _text(value, where: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ConfigError(f"{where}: expected text, got {value!r}. "
                          "Put it in quotes if it is a name or an expression")
    if not str(value).strip():
        raise ConfigError(f"{where}: is empty")
    return str(value)


def _items(value, where: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list")
    return value


def _unique(names: list[str], where: str) -> None:
    for name in names:
        if names.count(name) > 1:
            raise ConfigError(f"{where}: {name} is listed twice")


def from_yaml(text: str) -> Config:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise ConfigError(f"not valid YAML: {err}") from err

    data = _section(data, "config", {"module", "files", "clock", "reset", "ports"},
                    {"parameters", "imports"})
    clock = _section(data["clock"], "clock", {"port", "period_ns"})
    reset = _section(data["reset"], "reset", {"port", "active"}, {"async"})

    parameters = []
    for n, item in enumerate(_items(data.get("parameters"), "parameters"), 1):
        where = f"parameter {n}"
        item = _section(item, where, {"name", "value"}, {"type", "local"})
        local = item.get("local", False)
        if not isinstance(local, bool):
            raise ConfigError(f"{where}: local must be true or false")
        parameters.append(Parameter(
            name=_text(item["name"], where + " name"),
            value=_text(item["value"], where + " value"),
            type=_text(item["type"], where + " type") if item.get("type") else "",
            local=local))

    ports = []
    for n, item in enumerate(_items(data["ports"], "ports"), 1):
        where = f"port {n}"
        item = _section(item, where, {"name", "direction", "type"}, {"dims"})
        ports.append(Port(
            name=_text(item["name"], where + " name"),
            direction=_text(item["direction"], where + " direction"),
            type=_text(item["type"], where + " type"),
            dims=_text(item["dims"], where + " dims") if item.get("dims") else ""))

    def port_name(value, where):
        return None if value is None else _text(value, where)

    config = Config(
        module=_text(data["module"], "module"),
        files=[_text(f, "files") for f in _items(data["files"], "files")],
        imports=[_text(i, "imports") for i in _items(data.get("imports"), "imports")],
        clock=port_name(clock["port"], "clock port"),
        clock_period_ns=clock["period_ns"],
        reset=port_name(reset["port"], "reset port"),
        reset_active=reset["active"],
        reset_async=reset.get("async", False),
        parameters=parameters,
        ports=ports)
    _check(config)
    return config


def _check(config: Config) -> None:
    if not config.files:
        raise ConfigError("files: list at least one source file")
    if not config.ports:
        raise ConfigError("ports: list at least one port")
    _unique([p.name for p in config.ports], "ports")
    _unique([p.name for p in config.parameters], "parameters")

    for port in config.ports:
        if port.direction not in ("input", "output"):
            raise ConfigError(f"port {port.name}: direction must be input or output")

    inputs = [p.name for p in config.ports if p.direction == "input"]
    for role, name in (("clock", config.clock), ("reset", config.reset)):
        if name is not None and name not in inputs:
            raise ConfigError(f"{role}: {name} is not an input of {config.module}")
    if config.clock and config.clock == config.reset:
        raise ConfigError(f"clock and reset are both {config.clock}")

    period = config.clock_period_ns
    if isinstance(period, bool) or not isinstance(period, (int, float)) or not period > 0:
        raise ConfigError("clock: period_ns must be a number above 0")
    if config.reset_active not in ("low", "high"):
        raise ConfigError("reset: active must be low or high")
    if not isinstance(config.reset_async, bool):
        raise ConfigError("reset: async must be true or false")


def load(path: str | Path) -> Config:
    """Read and check a config file."""
    try:
        return from_yaml(Path(path).read_text(encoding="utf-8"))
    except OSError as err:
        raise ConfigError(f"cannot read {path}: {err.strerror}") from err
    except ConfigError as err:
        raise ConfigError(f"{path}: {err}") from err
