"""Compiles testbenches, runs their tests and writes a report.

Works as `uvmgen run`, and as `python -m uvmgen.run` where the packages for the
parser and the templates are not installed. Put `score` first to test a
testbench with the bugs that `uvmgen inject` made.
"""

from __future__ import annotations

import argparse
import re
import signal
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from uvmgen import report, simulators
from uvmgen.results import ERROR, FAILED, INCOMPLETE, PASSED, TIMEOUT, Result, event, read_log, tool_errors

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


def build(bench: Testbench, simulator, processes, timeout: float, show) -> Result | None:
    """Compile a testbench. Returns None if it worked, or what went wrong."""
    bench.logs.mkdir(exist_ok=True)
    log = bench.logs / "build.log"
    with simulator.build_lock:
        show(f"{bench.name}: building")
        script = simulator.build(bench.module, bench.logs)
        code, seconds = processes.run(script, bench.sim, log, timeout)
    if code == 0:
        return None
    verdict = TIMEOUT if code is None else ERROR
    message = ("the build took too long" if code is None else
               "did not compile\n" + (tool_errors(_read(log)) or f"exit code {code}"))
    show(f"{bench.name}: {verdict}, {message}")
    return Result(bench.name, "", 0, verdict, message, seconds=seconds, log=str(log))


def simulate(bench: Testbench, test: str, seed: int, simulator, processes,
             timeout: float, bug: int = 0) -> Result:
    """Run one test of a testbench that is already built."""
    name = f"{test}_{seed}" + (f"_bug{bug}" if bug else "")
    log = bench.logs / f"{name}.log"
    script = simulator.simulate(bench.module, test, seed, bench.logs / name, bug)
    code, seconds = processes.run(script, bench.sim, log, timeout)
    return Result(bench.name, test, seed, seconds=round(seconds, 1), log=str(log),
                  **read_log(_read(log), code))


def run_testbench(bench: Testbench, tests: list[str], seeds: list[int], simulator,
                  processes, timeout: float, show, events: bool = False) -> list[Result]:
    """Build once, then run every test with every seed."""
    def publish(r):
        if events:
            event("result", r.testbench, r.test, r.seed, r.verdict,
                  "" if r.coverage is None else f"{r.coverage:.1f}%", r.message, r.log)

    runs = [(test, seed) for test in tests for seed in seeds]
    failure = build(bench, simulator, processes, timeout, show)
    if failure:
        results = [replace(failure, test=test, seed=seed) for test, seed in runs]
        for result in results:
            publish(result)
        return results

    results = []
    for test, seed in runs:
        result = simulate(bench, test, seed, simulator, processes, timeout)
        results.append(result)
        publish(result)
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


def show(text: str) -> None:
    print(text, flush=True)


@contextmanager
def session(args, jobs: int):
    """A simulator, and a guarantee that nothing keeps running afterwards."""
    simulator = simulators.choose(args)
    processes = simulators.Processes()

    def interrupt(*_):
        raise KeyboardInterrupt

    # Being stopped from outside has to stop the simulators too, like Ctrl+C.
    previous = signal.signal(signal.SIGTERM, interrupt)
    pool = ThreadPoolExecutor(jobs)
    try:
        yield simulator, processes, pool
    finally:
        signal.signal(signal.SIGTERM, previous)
        processes.stop()
        pool.shutdown()
        simulator.clean()


def run(args) -> int:
    benches = [Testbench(folder) for folder in args.folders]
    if args.list_tests:
        for bench in benches:
            print("\n".join(bench.tests()))
        return 0
    if len({b.folder for b in benches}) != len(benches):
        raise simulators.SetupError("the same testbench is listed twice")
    plans = [(bench, bench.tests(args.test)) for bench in benches]
    for bench, tests in plans:
        if not tests:
            raise simulators.SetupError(f"{bench.name} has no tests")
    seeds = list(range(args.seed, args.seed + args.seeds))
    if args.events:
        event("plan", sum(len(tests) for _, tests in plans) * len(seeds))
    started, clock = time.strftime("%Y-%m-%d %H:%M"), time.monotonic()
    try:
        with session(args, args.jobs) as (simulator, processes, pool):
            # Tests of one testbench share its build folder, so only whole
            # testbenches run side by side.
            futures = [pool.submit(run_testbench, bench, tests, seeds, simulator, processes,
                                   args.timeout, show, args.events) for bench, tests in plans]
            results = [result for future in futures for result in future.result()]
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
        return 130

    info = {"simulator": f"{simulator.name} {simulator.version}".strip(), "started": started,
            "seconds": round(time.monotonic() - clock, 1)}
    page = report.write(results, info, args.output.resolve())
    print(f"\n{report.totals(results)}\nReport: {page}")
    if args.events:
        event("summary", report.totals(results))
        event("report", page)
    return exit_code(results)


def positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def add_simulator_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("-t", "--test", action="append",
                        help="run only this test, such as smoke (can be repeated)")
    parser.add_argument("--seed", type=int, default=1, help="first random seed (default: 1)")
    parser.add_argument("--seeds", type=positive, default=1, metavar="N",
                        help="run each test with N seeds")
    parser.add_argument("--timeout", type=positive, default=900, metavar="SECONDS",
                        help="limit for each build and each test (default: 900)")
    parser.add_argument("-o", "--output", type=Path, default=Path("uvm_report"),
                        help="folder for the report (default: uvm_report)")
    parser.add_argument("--simulator", choices=["auto", *simulators.SIMULATORS], default="auto")
    parser.add_argument("--vivado", metavar="FOLDER", help="Vivado's folder, if it is not found")
    parser.add_argument("--uvm", metavar="FOLDER", help="UVM source, for Verilator")
    parser.add_argument("--events", action="store_true",
                        help="also print the results as lines that the GUI reads")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folders", nargs="+", type=Path,
                        help="generated testbench folders, or the design folders above them")
    parser.add_argument("-j", "--jobs", type=positive, default=1, metavar="N",
                        help="testbenches to run at the same time (default: 1)")
    parser.add_argument("--list-tests", action="store_true",
                        help="only print the names of the tests")
    add_simulator_arguments(parser)


def main(argv: list[str] | None = None) -> int:
    from uvmgen import score               # it uses this module

    argv = sys.argv[1:] if argv is None else argv
    command = score if argv[:1] == ["score"] else sys.modules[__name__]
    parser = argparse.ArgumentParser(prog="python -m uvmgen.run", description=command.__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    command.add_arguments(parser)
    args = parser.parse_args(argv[1:] if command is score else argv)
    try:
        return command.run(args)
    except (simulators.SetupError, OSError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
