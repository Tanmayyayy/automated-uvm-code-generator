"""Runs a testbench against each injected bug and counts how many it catches.

Takes the folders that `uvmgen inject` writes. Works as `uvmgen score`, and as
`python -m uvmgen.run score` where no packages are installed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from uvmgen import report
from uvmgen import run as runner
from uvmgen.results import FAILED, PASSED, TIMEOUT, event
from uvmgen.simulators import SetupError

CAUGHT = "caught"
MISSED = "missed"
NO_EFFECT = "no effect"             # a person marked it, and no test caught it
UNCLEAR = "unclear"                 # the simulation broke, so nobody knows
STATUSES = (MISSED, UNCLEAR, NO_EFFECT, CAUGHT)


@dataclass
class Outcome:
    key: str
    file: str
    line: int
    column: int
    code: str
    before: str
    after: str
    no_effect: str
    status: str = ""
    caught_by: list[str] = field(default_factory=list)
    message: str = ""
    log: str = ""
    seconds: float = 0.0


@dataclass
class Score:
    """The outcomes for one design."""
    design: str
    folder: str
    tests: list[str]
    seeds: list[int]
    injected: int                   # there can be more bugs than were run
    every_test: bool
    problem: str = ""               # why the bugs could not be run
    outcomes: list[Outcome] = field(default_factory=list)

    def count(self, status: str) -> int:
        return sum(o.status == status for o in self.outcomes)

    @property
    def total(self) -> int:
        """The bugs that a test should catch. An unclear one is not counted as caught."""
        return len(self.outcomes) - self.count(NO_EFFECT)

    @property
    def percent(self) -> int:
        """Rounded down, so that 100 always means every bug."""
        return 100 * self.count(CAUGHT) // self.total if self.total else 0


class Bugs:
    """A folder made by `uvmgen inject`."""

    def __init__(self, folder: Path):
        folder = Path(folder).resolve()
        if not (folder / "bugs.json").is_file() and (folder / "bugs/bugs.json").is_file():
            folder = folder / "bugs"        # the design's folder also works
        if not (folder / "bugs.json").is_file():
            raise SetupError(f"{folder} has no bugs.json. Make it with `uvmgen inject`")
        self.folder = folder
        info = json.loads((folder / "bugs.json").read_text(encoding="utf-8"))
        self.module = info["module"]
        self.all = info["bugs"]
        self.made_from = info["made_from"]
        self.bench = runner.Testbench(folder / "uvm")
        self.bench.name = self.module

    def outdated(self) -> list[str]:
        """The original files that have changed since the bugs were injected."""
        changed = []
        for name, digest in self.made_from.items():
            path = self.folder / name
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                changed.append(path.name)
        return changed

    def choose(self, keys: list[str] | None, sample: int | None) -> list[dict]:
        bugs = self.all
        if keys:
            bugs = [b for b in bugs if b["key"] in keys]
        if sample and sample < len(bugs):
            # Always the same choice, so that two scores can be compared.
            chosen = random.Random(1).sample(range(len(bugs)), sample)
            bugs = [bugs[n] for n in sorted(chosen)]
        return bugs


def _run_bug(bug: dict, bench, runs, every_test: bool, simulator, processes,
             limit: float) -> Outcome:
    number = bug["id"]
    outcome = Outcome(**{k: v for k, v in bug.items() if k != "id"})
    broken = None
    for test, seed in runs:
        result = runner.simulate(bench, test, seed, simulator, processes, limit, number)
        outcome.seconds = round(outcome.seconds + result.seconds, 1)
        if result.verdict in (FAILED, TIMEOUT):
            if not outcome.caught_by:
                outcome.message, outcome.log = result.message, result.log
            if test not in outcome.caught_by:
                outcome.caught_by.append(test)
            if not every_test:
                break
        elif result.verdict != PASSED:
            broken = broken or result
    if outcome.caught_by:
        outcome.status = CAUGHT
    elif broken:
        outcome.status = UNCLEAR
        outcome.message, outcome.log = f"{broken.verdict}: {broken.message}", broken.log
    else:
        outcome.status = NO_EFFECT if outcome.no_effect else MISSED
    return outcome


def score_design(bugs: Bugs, chosen: list[dict], tests: list[str], args, simulator,
                 processes, pool) -> Score:
    bench, show = bugs.bench, runner.show
    seeds = list(range(args.seed, args.seed + args.seeds))
    score = Score(bugs.module, str(bugs.folder), tests, seeds, len(bugs.all), args.every_test)
    runs = [(test, seed) for test in tests for seed in seeds]

    failure = runner.build(bench, simulator, processes, args.timeout, show)
    if failure:
        score.problem = failure.message
        return score
    # A test that fails without a bug would seem to catch everything.
    slowest = 0.0
    for test, seed in runs:
        result = runner.simulate(bench, test, seed, simulator, processes, args.timeout)
        if result.verdict != PASSED:
            score.problem = (f"{test} with seed {seed} has to pass without a bug first: "
                             f"{result.verdict}, {result.message}")
            show(f"{bench.name}: {score.problem}")
            return score
        slowest = max(slowest, result.seconds)
    show(f"{bench.name}: all tests pass without a bug, now {len(chosen)} bugs")

    # A bug can make a design hang. Don't wait the full time for each of those.
    limit = min(args.timeout, max(60, 10 * slowest))
    futures = [pool.submit(_run_bug, bug, bench, runs, args.every_test, simulator,
                           processes, limit) for bug in chosen]
    for number, future in enumerate(futures, 1):
        o = future.result()
        score.outcomes.append(o)
        if args.events:
            event("bug", o.key, f"{o.file}:{o.line}", o.before, o.after, o.status,
                  " ".join(o.caught_by), o.message or o.no_effect, o.log)
        by = f" by {', '.join(o.caught_by)}" if o.caught_by else ""
        show(f"{bench.name}: {number}/{len(chosen)} {o.key} {o.file}:{o.line} {o.status}{by}")
        if o.status == CAUGHT and o.no_effect:
            show(f"warning: {o.key} is marked as having no effect, but {o.caught_by[0]} caught it")
    return score


def run(args) -> int:
    designs = [Bugs(folder) for folder in args.folders]
    if len({d.folder for d in designs}) != len(designs):
        raise SetupError("the same folder is listed twice")
    known = {bug["key"] for d in designs for bug in d.all}
    for key in args.bug or []:
        if key not in known:
            raise SetupError(f"there is no bug {key}")
    plans = []
    for design in designs:
        tests, chosen = design.bench.tests(args.test), design.choose(args.bug, args.sample)
        if not tests:
            raise SetupError(f"{design.module} has no tests")
        if not chosen and args.bug:
            continue                        # the bugs that were asked for are in another design
        if not chosen:
            raise SetupError(f"there are no bugs in {design.folder}")
        changed = design.outdated()
        if changed:
            print(f"warning: {', '.join(changed)} changed after the bugs were injected. "
                  "Run `uvmgen inject` again for a correct score", file=sys.stderr)
        plans.append((design, chosen, tests))

    if args.events:
        event("plan", sum(len(chosen) for _, chosen, _ in plans))
    started, clock = time.strftime("%Y-%m-%d %H:%M"), time.monotonic()
    try:
        with runner.session(args, args.jobs) as (simulator, processes, pool):
            if args.jobs > 1 and not simulator.parallel_tests:
                raise SetupError(f"{simulator.name} can only run one bug at a time, "
                                 "so leave out --jobs")
            scores = [score_design(design, chosen, tests, args, simulator, processes, pool)
                      for design, chosen, tests in plans]
    except KeyboardInterrupt:
        print("stopped", file=sys.stderr)
        return 130

    info = {"simulator": f"{simulator.name} {simulator.version}".strip(), "started": started,
            "seconds": round(time.monotonic() - clock, 1)}
    page = report.write_scores(scores, info, args.output.resolve())
    print()
    for score in scores:
        print(report.score_line(score))
    print(f"Report: {page}")
    if args.events:
        event("summary", "; ".join(report.score_line(s) for s in scores))
        event("report", page)
    if any(s.problem for s in scores):
        return 1
    return 1 if any(s.percent < args.min_score for s in scores) else 0


def _percent(text: str) -> int:
    value = int(text)
    if not 0 <= value <= 100:
        raise argparse.ArgumentTypeError("must be from 0 to 100")
    return value


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("folders", nargs="+", type=Path,
                        help="folders made by `uvmgen inject`, or the design folders above them")
    parser.add_argument("--every-test", action="store_true",
                        help="run all tests on each bug, to compare the tests. "
                             "Without it, a bug is done when one test catches it")
    parser.add_argument("--bug", action="append", metavar="KEY",
                        help="run only this bug (can be repeated)")
    parser.add_argument("--sample", type=runner.positive, metavar="N",
                        help="run only N bugs of each design, for a large design")
    parser.add_argument("--min-score", type=_percent, default=0, metavar="PERCENT",
                        help="exit with 1 if a score is lower")
    parser.add_argument("-j", "--jobs", type=runner.positive, default=1, metavar="N",
                        help="bugs to run at the same time (default: 1, Verilator only)")
    runner.add_simulator_arguments(parser)
