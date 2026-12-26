"""Tests the score with a stand-in simulator that reacts to the chosen bug."""

import json
import os
import re
import subprocess
import sys

import pytest

from uvmgen import run
from test_run import REPO, SCB, bench, log, posix, printing, tools  # noqa: F401

FAILS = printing(log("FAILED", 1, SCB.format(5, 0)))
PASSES = printing(log())

# Bug 1 is caught by the random test, 2 by both, 3 by none, 4 has no effect and
# 5 breaks the simulation.
SIMULATOR = f"""
case "$*" in
  *smoke*UVMGEN_BUG=2*|*random*UVMGEN_BUG=[12]*) {FAILS}
  ;;
  *UVMGEN_BUG=5*) echo 'FATAL_ERROR: Iteration limit'; exit 1 ;;
  *) {PASSES}
  ;;
esac"""


@pytest.fixture
def bugs(bench):                                                        # noqa: F811
    folder = bench.parent
    write(folder, 5)
    return folder


def write(folder, count, no_effect=(4,)):
    entries = [{"id": n, "key": f"key{n}", "file": "m.sv", "line": n, "column": 1,
                "code": f"assign y{n} = a < b;", "before": "a < b", "after": "a <= b",
                "no_effect": "same <result>" if n in no_effect else ""}
               for n in range(1, count + 1)]
    (folder / "bugs.json").write_text(json.dumps({"module": "m", "made_from": {},
                                                  "bugs": entries}))


def score(folder, out, *options):
    code = run.main(["score", str(folder), "-o", str(out), *options])
    return code, json.loads((out / "score.json").read_text())["designs"][0]


@posix
def test_score(bugs, tools, tmp_path, capsys):                          # noqa: F811
    calls = tools(SIMULATOR)
    code, data = score(bugs, tmp_path / "o")
    assert code == 0
    assert [o["status"] for o in data["outcomes"]] == [
        "caught", "caught", "missed", "no effect", "unclear"]
    # The marked bug doesn't count, and the unclear one counts as not caught.
    assert (data["caught"], data["total"], data["percent"]) == (2, 4, 50)
    assert calls().count("xvlog") == 1
    # Bug 2 was caught by the first test, so the second one was not needed.
    assert [m for m in re.findall(r"m_(\w+)_test.*BUG=2", calls())] == ["smoke"]
    assert "m: caught 2 of 4 bugs (50%), 1 missed, 1 unclear, 1 more marked as having no effect" \
        in capsys.readouterr().out
    page = (tmp_path / "o/score.html").read_text()
    assert page.index("Missed: 1") < page.index("Caught: 2")
    assert "same &lt;result&gt;" in page and "a &lt;= b" in page
    assert "result: expected 0x1, got 0x0" in page and "Iteration limit" in page


@posix
def test_every_test(bugs, tools, tmp_path):                             # noqa: F811
    tools(SIMULATOR)
    _, data = score(bugs, tmp_path / "o", "--every-test")
    assert [o["caught_by"] for o in data["outcomes"]][:2] == [
        ["m_random_test"], ["m_smoke_test", "m_random_test"]]
    assert "Caught by no other test" in (tmp_path / "o/score.html").read_text()


@posix
def test_tests_have_to_pass_without_a_bug(bugs, tools, tmp_path, capsys):   # noqa: F811
    calls = tools(FAILS)
    code, data = score(bugs, tmp_path / "o")
    assert (code, data["outcomes"]) == (1, [])
    assert "has to pass without a bug first: FAILED" in capsys.readouterr().out
    assert "UVMGEN_BUG" not in calls()


@posix
def test_a_wrong_mark_is_reported(bugs, tools, tmp_path, capsys):       # noqa: F811
    tools(SIMULATOR)
    write(bugs, 3, no_effect=(2,))
    _, data = score(bugs, tmp_path / "o")
    assert (data["caught"], data["total"]) == (2, 3)
    assert "key2 is marked as having no effect, but m_smoke_test caught it" \
        in capsys.readouterr().out
    assert "which is wrong" in (tmp_path / "o/score.html").read_text()


@posix
def test_part_of_the_bugs(bugs, tools, tmp_path, capsys):               # noqa: F811
    tools(SIMULATOR)
    _, data = score(bugs, tmp_path / "o", "--bug", "key3")
    assert [o["key"] for o in data["outcomes"]] == ["key3"]
    first = score(bugs, tmp_path / "o", "--sample", "2")[1]["outcomes"]
    again = score(bugs, tmp_path / "o", "--sample", "2")[1]["outcomes"]
    assert len(first) == 2 and [o["key"] for o in first] == [o["key"] for o in again]
    assert "only 2 of 5 injected bugs were run" in capsys.readouterr().out
    assert run.main(["score", str(bugs), "--bug", "nothing"]) == 2


@posix
@pytest.mark.parametrize("limit, code", [("50", 0), ("51", 1)])
def test_min_score(bugs, tools, tmp_path, limit, code):                 # noqa: F811
    tools(SIMULATOR)
    assert score(bugs, tmp_path / "o", "--min-score", limit)[0] == code


@posix
def test_a_failed_build(bugs, tools, tmp_path):                         # noqa: F811
    tools(SIMULATOR, xvlog="echo 'ERROR: [VRFC 10-1] bad'; exit 1")
    code, data = score(bugs, tmp_path / "o")
    assert code == 1 and "VRFC 10-1" in data["problem"]


@posix
def test_warns_when_the_design_changed(bugs, tools, tmp_path, capsys):  # noqa: F811
    tools(SIMULATOR)
    (bugs / "m.sv").write_text("new")
    info = json.loads((bugs / "bugs.json").read_text())
    (bugs / "bugs.json").write_text(json.dumps({**info, "made_from": {"m.sv": "0"}}))
    score(bugs, tmp_path / "o")
    assert "m.sv changed after the bugs were injected" in capsys.readouterr().err


def test_a_folder_without_bugs(tmp_path, capsys):
    assert run.main(["score", str(tmp_path)]) == 2
    assert "uvmgen inject" in capsys.readouterr().err


def test_needs_no_packages():
    code = ("import sys, uvmgen.score; "
            "sys.exit(any(m in sys.modules for m in ('yaml', 'jinja2', 'pyslang')))")
    assert subprocess.run([sys.executable, "-S", "-c", code], cwd=REPO,
                          env={**os.environ, "PYTHONPATH": str(REPO)}).returncode == 0
