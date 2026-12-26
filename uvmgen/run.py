"""Compiles testbenches, runs their tests and writes a report.

Works as `uvmgen run`, and as `python -m uvmgen.run` where the packages for the
parser and the templates are not installed.
"""

from __future__ import annotations

import argparse
import re
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from uvmgen import report, simulators
from uvmgen.results import ERROR, FAILED, INCOMPLETE, PASSED, TIMEOUT, Result, read_log, tool_errors

TEST_CLASS = re.compile(r"^\s*class\s+(\w+_test)\s+extends\b", re.MULTILINE)


class Testbench:
    """A generated testbench folder, with its `tb` and `sim` folders."""

    def __init__(self, folder: Path):
        folder = Path(folder).resolve()
        if not (folder / "sim").is_dir() and (folder / "uvm").is_dir():
            folder = folder / "uvm"         # the design's folder also works
        tops = sorted((folder / "tb").glob("*_tb_top.sv"))
        if len(tops) != 1 or not (folder / "sim/filelist.f").is_file():
            raise simulators.SetupError(f"{folder} is not a generated testbench")
        self.folder = folder
        self.sim = folder / "sim"
        self.logs = self.sim / "logs"
        self.module = tops[0].name[:-len("_tb_top.sv")]
        self.name = folder.parent.name if folder.name == "uvm" else folder.name

    def tests(self, wanted: list[str] | None = None) -> list[str]:
        """All tests but the base test, or the ones asked for."""
        names = []
        for path in sorted((self.folder / "tb").glob("*.sv*")):
            text = re.sub(r"//[^\n]*", "", path.read_text(encoding="utf-8"))
            names += TEST_CLASS.findall(text)
        names = [n for n in dict.fromkeys(names) if n != f"{self.module}_base_test"]
        if not wanted:
            return names
        chosen = []
        for name in wanted:                 # `smoke` is short for MODULE_smoke_test
            full = name if name in names else f"{self.module}_{name}_test"
            if full not in names:
                raise simulators.SetupError(f"{self.name} has no test {name}. "
                                            f"It has: {', '.join(names)}")
            chosen.append(full)
        return list(dict.fromkeys(chosen))


def _read(path: Path) -> str:
    # Vivado can put bytes in a log that are not valid text.
    return path.read_text(encoding="utf-8", errors="replace")


def run_testbench(bench: Testbench, tests: list[str], seeds: list[int], simulator,
                  processes, timeout: float, show) -> list[Result]:
    """Build once, then run every test with every seed."""
    bench.logs.mkdir(exist_ok=True)
    runs = [(test, seed) for test in tests for seed in seeds]
    log = bench.logs / "build.log"
    with simulator.build_lock:
        show(f"{bench.name}: building")
        script = simulator.build(bench.module, bench.logs)
        code, seconds = processes.run(script, bench.sim, log, timeout)
    if code != 0:
        verdict = TIMEOUT if code is None else ERROR
        message = ("the build took too long" if code is None else
                   "did not compile\n" + (tool_errors(_read(log)) or f"exit code {code}"))
        show(f"{bench.name}: {verdict}, {message}")
        return [Result(bench.name, test, seed, verdict, message, seconds=seconds, log=str(log))
                for test, seed in runs]

    results = []
    for test, seed in runs:
        log = bench.logs / f"{test}_{seed}.log"
        script = simulator.simulate(bench.module, test, seed, bench.logs)
        code, seconds = processes.run(script, bench.sim, log, timeout)
        seconds = round(seconds, 1)
        result = Result(bench.name, test, seed, seconds=seconds, log=str(log),
                        **read_log(_read(log), code))
        results.append(result)
        coverage = "" if result.coverage is None else f", coverage {result.coverage:.1f}%"
        problem = f", {result.message}" if result.message else ""
        show(f"{bench.name}: {test} seed {seed}: {result.verdict}{coverage}{problem}")
    return results


def exit_code(results: list[Result]) -> int:
    """0 all passed, 1 something failed, 3 only models are missing."""
    verdicts = {r.verdict for r in results}
    if verdicts & {FAILED, ERROR, TIMEOUT}:
        return 1
    if INCOMPLETE in verdicts:
        return 3
    return 0 if verdicts == {PASSED} else 1


def run(args) -> int:
    benches = [Testbench(folder) for folder in args.folders]
    if len({b.folder for b in benches}) != len(benches):
        raise simulators.SetupError("the same testbench is listed twice")
    plans = [(bench, bench.tests(args.test)) for bench in benches]
    for bench, tests in plans:
        if not tests:
            raise simulators.SetupError(f"{bench.name} has no tests")
    seeds = list(range(args.seed, args.seed + args.seeds))
    simulator = simulators.choose(args)
    processes = simulators.Processes()

    def show(text):
        print(text, flush=True)

    def interrupt(*_):
        raise KeyboardInterrupt

    # Being stopped from outside has to stop the simulators too, like Ctrl+C.
    previous = signal.signal(signal.SIGTERM, interrupt)
    started, clock = time.strftime("%Y-%m-%d %H:%M"), time.monotonic()
    pool = ThreadPoolExecutor(args.jobs)
    try:
        # Tests of one testbench share its build folder, so only whole
        # testbenches run side by side.
        futures = [pool.submit(run_testbench, bench, tests, seeds, simulator, processes,
                               args.timeout, show) for bench, tests in plans]
        results = [result for future in futures for result in future.result()]
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous)
        processes.stop()
        pool.shutdown()
        simulator.clean()

    info = {"simulator": f"{simulator.name} {simulator.version}".strip(), "started": started,
            "seconds": round(time.monotonic() - clock, 1)}
    page = report.write(results, info, args.output.resolve())
    print(f"\n{report.totals(results)}\nReport: {page}")
    return exit_code(results)


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folders", nargs="+", type=Path,
                        help="generated testbench folders, or the design folders above them")
    parser.add_argument("-t", "--test", action="append",
                        help="run only this test, such as smoke (can be repeated)")
    parser.add_argument("--seed", type=int, default=1, help="first random seed (default: 1)")
    parser.add_argument("--seeds", type=_positive, default=1, metavar="N",
                        help="run each test with N seeds")
    parser.add_argument("-j", "--jobs", type=_positive, default=1, metavar="N",
                        help="testbenches to run at the same time (default: 1)")
    parser.add_argument("--timeout", type=_positive, default=900, metavar="SECONDS",
                        help="limit for each build and each test (default: 900)")
    parser.add_argument("-o", "--output", type=Path, default=Path("uvm_report"),
                        help="folder for the report (default: uvm_report)")
    parser.add_argument("--simulator", choices=["auto", *simulators.SIMULATORS], default="auto")
    parser.add_argument("--vivado", metavar="FOLDER", help="Vivado's folder, if it is not found")
    parser.add_argument("--uvm", metavar="FOLDER", help="UVM source, for Verilator")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m uvmgen.run", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    add_arguments(parser)
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (simulators.SetupError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
