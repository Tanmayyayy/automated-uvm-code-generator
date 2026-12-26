"""Command line: from a module to a config, a testbench and its results."""

import argparse
import os
import sys
from dataclasses import replace
from pathlib import Path

from uvmgen import config as cfg
from uvmgen import inject as injector
from uvmgen import run as runner
from uvmgen import score as scorer
from uvmgen.generator import render, rtl_paths
from uvmgen.regions import RegionError, write_files
from uvmgen.simulators import SetupError
from uvmgen.sv_parser import ParseError, ParseResult, parse


def _relative(path: Path, folder: Path) -> str:
    """Path from the config's folder, with / so it works on every system."""
    try:
        return Path(os.path.relpath(path, folder)).as_posix()
    except ValueError:              # another drive on Windows
        return path.resolve().as_posix()


def _print_warnings(result: ParseResult) -> None:
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)


def run_parse(args) -> None:
    result = parse(args.files, args.module)
    output = args.output or Path(f"{result.config.module}.yaml")
    if output.exists() and not args.force:
        raise cfg.ConfigError(f"{output} exists and may have your edits. "
                              "Use --force to replace it")
    result.config.files = [_relative(f, output.parent) for f in args.files]
    output.write_text(cfg.to_yaml(result.config, result.notes), encoding="utf-8", newline="\n")

    _print_warnings(result)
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


def _parse_again(config: cfg.Config, path: Path) -> ParseResult:
    return parse([path.parent / f for f in config.files], config.module)


def _compare_reset(config: cfg.Config, rtl: cfg.Config) -> None:
    """Warn when the RTL seems to use the same reset in another way."""
    def describe(c):
        return f"{'asynchronous' if c.reset_async else 'synchronous'}, active {c.reset_active}"

    if config.reset and config.reset == rtl.reset and describe(config) != describe(rtl):
        print(f"warning: the config says that {config.reset} is {describe(config)}, "
              f"but the RTL looks like {describe(rtl)}", file=sys.stderr)


def _load_checked(path: Path) -> cfg.Config:
    """Load a config, and stop if the RTL has changed since it was written."""
    config = cfg.load(path)
    rtl = _parse_again(config, path).config
    problems = differences(config, rtl)
    if problems:
        raise cfg.ConfigError(f"{path} does not match the RTL:\n  "
                              + "\n  ".join(problems)
                              + f"\nRun `uvmgen update {path}` to bring in the changes")
    _compare_reset(config, rtl)
    return config


def run_check(args) -> None:
    _load_checked(args.config)
    print(f"{args.config}: OK")


def merge_config(old: cfg.Config, rtl: cfg.Config) -> cfg.Config:
    """Ports from the RTL, and the settings that a person chose from the config."""
    inputs = [p.name for p in rtl.ports if p.direction == "input"]
    values = {p.name: p.value for p in old.parameters if not p.local}
    parameters = [replace(p, value=values.get(p.name, p.value)) if not p.local else p
                  for p in rtl.parameters]
    merged = replace(rtl, files=old.files, parameters=parameters,
                     clock_period_ns=old.clock_period_ns)
    # null is also a choice, so keep it. Only a port that is gone needs a new guess.
    if old.clock is None or old.clock in inputs:
        merged.clock = old.clock
    if old.reset is None or old.reset in inputs:
        merged.reset = old.reset
        merged.reset_active, merged.reset_async = old.reset_active, old.reset_async
    if merged.reset == merged.clock:
        merged.reset = None
    return merged


def run_update(args) -> None:
    old = cfg.load(args.config)
    result = _parse_again(old, args.config)
    changes = differences(old, result.config)
    merged = merge_config(old, result.config)
    _print_warnings(result)
    _compare_reset(merged, result.config)
    if merged == old:
        print(f"{args.config}: already matches the RTL")
        return
    # The notes on the clock and the reset describe the parser's own guess.
    notes = {k: v for k, v in result.notes.items()
             if k not in ("clock", "reset") or getattr(merged, k) == getattr(result.config, k)}
    args.config.write_text(cfg.to_yaml(merged, notes), encoding="utf-8", newline="\n")
    print(f"{args.config}: updated")
    for change in changes:
        print(f"  {change}")
    for role in ("clock", "reset"):
        before, after = getattr(old, role), getattr(merged, role)
        if before != after:
            print(f"  {role} was {before or 'none'}, now {after or 'none'}")


def run_generate(args) -> None:
    config = _load_checked(args.config)
    output = args.output or args.config.parent / "uvm"
    files = render(config, rtl_paths(config, args.config.parent, output), args.config.name)
    report = write_files(output, files, args.force)

    print(f"{output}: {len(report.written)} files written, {len(report.unchanged)} unchanged")
    for item in report.kept:
        print(f"  kept your code in {item}")
    for item in report.leftover:
        print(f"  {item} is not generated any more. Delete it if you don't need it")


def run_inject(args) -> None:
    config = _load_checked(args.config)
    folder = args.config.parent
    output = args.output or folder / "bugs"
    result = injector.inject(config, args.config, args.testbench or folder / "uvm", output)
    marked = sum(bool(b.no_effect) for b in result.bugs)
    print(f"{output}: {len(result.bugs)} bugs in a copy of {config.module}"
          + (f", {marked} of them marked as having no effect" if marked else ""))
    if result.left_out:
        print(f"  left out {result.left_out} changes that do not compile")
    for key in result.unknown:
        print(f"warning: {injector.no_effect_file(args.config)} lists {key}, but there is no "
              "such bug any more. Its line has changed, so check it again", file=sys.stderr)
    if args.list:
        for bug in result.bugs:
            print(f"  {bug.key}  {bug.file}:{bug.line}:{bug.column}  {bug.before}  ->  {bug.after}")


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

    p = commands.add_parser("update", help="bring RTL changes into a config file, "
                                           "keeping the settings")
    p.add_argument("config", type=Path)
    p.set_defaults(run=run_update)

    p = commands.add_parser("generate", help="write the testbench, keeping your code in it")
    p.add_argument("config", type=Path)
    p.add_argument("-o", "--output", type=Path,
                   help="folder (default: uvm, next to the config file)")
    p.add_argument("--force", action="store_true",
                   help="replace files edited outside the user regions, after a .bak copy")
    p.set_defaults(run=run_generate)

    p = commands.add_parser("run", help="simulate testbenches and write a report")
    runner.add_arguments(p)
    p.set_defaults(run=runner.run)

    p = commands.add_parser("inject", help="put bugs into a copy of the design, "
                                           "to test the testbench")
    p.add_argument("config", type=Path)
    p.add_argument("-t", "--testbench", type=Path,
                   help="testbench folder (default: uvm, next to the config file)")
    p.add_argument("-o", "--output", type=Path,
                   help="folder for the copy (default: bugs, next to the config file)")
    p.add_argument("-l", "--list", action="store_true", help="print every bug")
    p.set_defaults(run=run_inject)

    p = commands.add_parser("score", help="count how many injected bugs the tests catch")
    scorer.add_arguments(p)
    p.set_defaults(run=scorer.run)

    args = parser.parse_args(argv)
    try:
        return args.run(args) or 0
    except (cfg.ConfigError, ParseError, RegionError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except SetupError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
