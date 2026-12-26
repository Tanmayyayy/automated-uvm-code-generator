"""Reads the log of a simulation and decides how the test ended.

This file, simulators.py, report.py and run.py use only the standard library
and work from Python 3.8, so that they run next to Vivado without installing
anything.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

PASSED = "PASSED"
FAILED = "FAILED"
INCOMPLETE = "INCOMPLETE"   # an output has no expected value yet
ERROR = "ERROR"             # did not compile, crashed, or gave no verdict
TIMEOUT = "TIMEOUT"
VERDICTS = (PASSED, FAILED, INCOMPLETE, ERROR, TIMEOUT)

VERDICT_LINE = re.compile(r"\[RESULT\] TEST (PASSED|FAILED|INCOMPLETE)(?:: (.*))?")
COVERAGE = re.compile(r"\[COV\] Functional coverage: ([\d.]+)%")
COUNT = re.compile(r"^UVM_(ERROR|FATAL) :\s*(\d+)", re.MULTILINE)
UVM_MESSAGE = re.compile(
    r"^UVM_(?:ERROR|FATAL) (?!:)(?:.*?)@ (\d+): \S+ \[(\w+)\] (.*)", re.MULTILINE)
TOOL_ERROR = re.compile(r"^(?:ERROR: |FATAL_ERROR: |%Error)(.*)", re.MULTILINE)


def event(kind: str, *fields) -> None:
    """Print one line for the GUI: @kind and the fields, with tabs between them."""
    cells = [re.sub(r"[\t\r\n]+", " ", str(f)) for f in fields]
    print("\t".join([f"@{kind}", *cells]), flush=True)


@dataclass
class Result:
    testbench: str
    test: str
    seed: int
    verdict: str
    message: str = ""               # the first error, or what is missing
    errors: int = 0
    coverage: float | None = None
    seconds: float = 0.0
    log: str = ""


def tool_errors(text: str, limit: int = 5) -> str:
    """The first messages of the compiler, for a build that failed."""
    found = [m[0].strip() for m in TOOL_ERROR.finditer(text)]
    return "\n".join(found[:limit])


def read_log(text: str, exit_code: int | None) -> dict:
    """Return the fields of a Result that come from the log.

    `exit_code` is None after a timeout.
    """
    fields = {"errors": sum(int(n) for _, n in COUNT.findall(text))}
    if coverage := COVERAGE.search(text):
        fields["coverage"] = float(coverage[1])

    first = ""
    if message := UVM_MESSAGE.search(text):
        first = f"{message[3].strip()} (at {int(message[1]) / 1000:g} ns, {message[2]})"

    line = VERDICT_LINE.search(text)
    if exit_code is None:
        return {**fields, "verdict": TIMEOUT,
                "message": first or "stopped because it took too long"}
    if not line:
        reason = first or tool_errors(text, 1) or f"no verdict in the log (exit code {exit_code})"
        return {**fields, "verdict": ERROR, "message": reason}

    verdict, detail = line[1], (line[2] or "").strip()
    # Trust the verdict only if everything else agrees with it.
    if verdict != FAILED and fields["errors"]:
        verdict = FAILED
    elif verdict != FAILED and exit_code != 0:
        return {**fields, "verdict": ERROR,
                "message": tool_errors(text, 1) or f"the simulator ended with exit code {exit_code}"}
    return {**fields, "verdict": verdict, "message": detail if verdict == INCOMPLETE else first}
