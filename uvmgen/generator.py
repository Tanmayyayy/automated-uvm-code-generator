"""Turns a Config into the text of a UVM testbench."""

import os
import re
from pathlib import Path, PurePosixPath

import jinja2

from uvmgen.config import Config, Port

VECTOR = re.compile(r"(logic|bit|reg)\b")
INTEGER = {"byte", "shortint", "int", "integer", "longint"}


class PortView:
    """A port, with the pieces of SystemVerilog that the templates need."""

    def __init__(self, port: Port, config: Config):
        self.name = port.name
        self.direction = port.direction
        self.type = port.type
        self.dims = f" {port.dims}" if port.dims else ""
        self.declared = self.name + self.dims
        self.is_clock = port.name == config.clock
        self.is_reset = port.name == config.reset

        single = port.type in ("logic", "bit", "reg")
        number = VECTOR.match(port.type) or port.type.split()[0] in INTEGER
        self.kind = ("array" if port.dims else "bit" if single
                     else "vector" if number else "named")

        # Sequences randomize inputs as two-state values, except for arrays: an
        # array of bit can't be assigned to an array of logic. Outputs stay
        # four-state, so that X is seen and can mean "not checked".
        self.rand_type = port.type if port.dims else VECTOR.sub("bit", port.type, count=1)
        self.sampled_type = re.sub(r"^bit\b", "logic", port.type)
        if self.sampled_type == "int":
            self.sampled_type = "integer"

        self.idle = "1'b0" if single else "'0" if number else f"{port.type}'(0)"
        if port.dims:
            self.idle = f"'{{default: {self.idle}}}"
        self.format = {"bit": "%0b", "vector": "0x%0h"}.get(self.kind, "%p")

    # An unpacked array is compared one element at a time.
    @property
    def index_names(self) -> list[str]:
        return [f"i{n}" for n in range(self.dims.count("["))]

    @property
    def index(self) -> str:
        return "".join(f"[{i}]" for i in self.index_names)


def _environment() -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.PackageLoader("uvmgen"),
        # {{ }} and {% %} mean something in SystemVerilog, so use other marks.
        variable_start_string="<<", variable_end_string=">>",
        block_start_string="<%", block_end_string="%>",
        comment_start_string="<#", comment_end_string="#>",
        trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True,
        undefined=jinja2.StrictUndefined)
    env.filters["pad"] = lambda text, items, key="name": str(text).ljust(
        max((len(getattr(i, key)) for i in items), default=0))
    return env


def render(config: Config, rtl_files: list[str], source: str = "a config file") -> dict[str, str]:
    """Return {file name: text}. `rtl_files` are paths from the sim folder."""
    env = _environment()
    ports = [PortView(p, config) for p in config.ports]
    special = ("is_clock", "is_reset")
    driven = [p for p in ports if p.direction == "input"
              and not any(getattr(p, s) for s in special)]
    values = {
        "config": config,
        "module": config.module,
        "ports": ports,
        "pins": [p for p in ports if not p.is_clock],       # all but the clock
        "inputs": driven,
        "outputs": [p for p in ports if p.direction == "output"],
        "reset": config.reset,
        "reset_on": "1'b0" if config.reset_active == "low" else "1'b1",
        "reset_off": "1'b1" if config.reset_active == "low" else "1'b0",
        # A design without a clock still needs one to pace the testbench.
        "clk": config.clock or "tb_clk",
        "skew_ns": f"{min(1, config.clock_period_ns / 10):g}",
        "overrides": [p for p in config.parameters if not p.local],
        "rtl_files": rtl_files,
        "source": source,
    }
    files = {}
    for name in sorted(env.list_templates(extensions=["j2"])):
        output = PurePosixPath(name.removesuffix(".j2"))
        if output.parent.name == "tb":
            output = output.with_name(f"{config.module}_{output.name}")
        files[str(output)] = env.get_template(name).render(values)
    return files


def rtl_paths(config: Config, config_folder: Path, output: Path) -> list[str]:
    """The RTL files as seen from the sim folder, with / on every system."""
    paths = []
    for name in config.files:
        path = (config_folder / name).resolve()
        try:
            paths.append(Path(os.path.relpath(path, (output / "sim").resolve())).as_posix())
        except ValueError:          # another drive on Windows
            paths.append(path.as_posix())
    return paths
