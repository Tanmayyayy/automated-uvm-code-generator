"""Command line: `uvmgen parse` writes a config, `uvmgen check` checks one."""

import argparse
import os
import sys
from pathlib import Path

from uvmgen import config as cfg
from uvmgen.sv_parser import ParseError, parse


def _relative(path: Path, folder: Path) -> str:
    """Path from the config's folder, with / so it works on every system."""
    try:
        return Path(os.path.relpath(path, folder)).as_posix()
    except ValueError:              # another drive on Windows
        return path.resolve().as_posix()


def run_parse(args) -> None:
    result = parse(args.files, args.module)
    output = args.output or Path(f"{result.config.module}.yaml")
    if output.exists() and not args.force:
        raise cfg.ConfigError(f"{output} exists and may have your edits. "
                              "Use --force to replace it")
    result.config.files = [_relative(f, output.parent) for f in args.files]
    output.write_text(cfg.to_yaml(result.config, result.notes), encoding="utf-8", newline="\n")

    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    c = result.config
    print(f"{output}: ports {len(c.ports)}, parameters {len(c.parameters)}, "
          f"clock {c.clock or 'none'}, reset {c.reset or 'none'}")


def differences(config: cfg.Config, rtl: cfg.Config) -> list[str]:
    """What the config says about the ports and parameters that the RTL doesn't."""
    found = []
    for kind, mine, theirs in (("port", config.ports, rtl.ports),
                               ("parameter", config.parameters, rtl.parameters)):
        mine = {item.name: item for item in mine}
        theirs = {item.name: item for item in theirs}
        found += [f"{kind} {n} is in the RTL but not in the config"
                  for n in theirs if n not in mine]
        found += [f"{kind} {n} is in the config but not in the RTL"
                  for n in mine if n not in theirs]
        if kind == "port":
            found += [f"port {n} is different in the RTL"
                      for n in mine if n in theirs and mine[n] != theirs[n]]
    return found


def run_check(args) -> None:
    config = cfg.load(args.config)
    files = [args.config.parent / f for f in config.files]
    problems = differences(config, parse(files, config.module).config)
    if problems:
        raise cfg.ConfigError(f"{args.config} does not match the RTL:\n  "
                              + "\n  ".join(problems))
    print(f"{args.config}: OK")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="uvmgen", description="Generate UVM testbenches from SystemVerilog modules.")
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("parse", help="read a module and write its config file")
    p.add_argument("files", nargs="+", type=Path, help="source files, packages first")
    p.add_argument("-m", "--module", help="module to read, if there are several")
    p.add_argument("-o", "--output", type=Path, help="config file (default: MODULE.yaml)")
    p.add_argument("--force", action="store_true", help="replace an existing config file")
    p.set_defaults(run=run_parse)

    p = commands.add_parser("check", help="check a config file against the RTL")
    p.add_argument("config", type=Path)
    p.set_defaults(run=run_check)

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (cfg.ConfigError, ParseError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    return 0
