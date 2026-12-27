"""Tests the runner with stand-in simulators, so no real one is needed."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from uvmgen import results, run, simulators
from uvmgen.results import read_log

REPO = Path(__file__).parent.parent

LOG = """\
UVM_INFO @ 0: reporter [RNTST] Running test m_smoke_test...
{errors}UVM_INFO ../tb/m_coverage.svh(47) @ 225000: uvm_test_top.env.coverage [COV] Functional coverage: 81.9%
UVM_INFO ../tb/m_test_lib.svh(42) @ 225000: uvm_test_top [RESULT] TEST {verdict}
--- UVM Report Summary ---
UVM_INFO :    7
UVM_ERROR :  {count}
UVM_FATAL :    0
"""
SCB = ("UVM_ERROR ../tb/m_scoreboard.svh(84) @ {}000: uvm_test_top.env.scoreboard [SCB] "
       "result: expected 0x1, got 0x{}\n")


def log(verdict="PASSED", count=0, errors=""):
    return LOG.format(verdict=verdict, count=count, errors=errors)


def test_passed():
    assert read_log(log(), 0) == {"errors": 0, "coverage": 81.9, "verdict": "PASSED",
                                  "message": ""}


def test_failed_shows_the_first_error():
    fields = read_log(log("FAILED", 2, SCB.format(335, 0) + SCB.format(1745, 7)), 0)
    assert (fields["verdict"], fields["errors"]) == ("FAILED", 2)
    assert fields["message"] == "result: expected 0x1, got 0x0 (at 335 ns, SCB)"


def test_incomplete_names_the_outputs():
    fields = read_log(log("INCOMPLETE: the scoreboard has no model for full, count"), 0)
    assert fields["verdict"] == "INCOMPLETE"
    assert fields["message"] == "the scoreboard has no model for full, count"


@pytest.mark.parametrize("text, code, verdict, message", [
    (log(count=3), 0, "FAILED", ""),                    # errors after the verdict
    (log(), 1, "ERROR", "exit code 1"),
    ("", 0, "ERROR", "no verdict"),
    ("UVM_INFO @ 0: x\nFATAL_ERROR: Iteration limit\n", 1, "ERROR", "Iteration limit"),
    ("UVM_FATAL @ 0: reporter [NOCOMP] No components\n", 0, "ERROR", "No components"),
    ("", None, "TIMEOUT", "too long"),
    ("", 139, "ERROR", "exit code 139"),
])
def test_a_pass_needs_everything_to_agree(text, code, verdict, message):
    fields = read_log(text, code)
    assert fields["verdict"] == verdict
    assert message in fields["message"]


# ------------------------------------------------------- with fake tools

@pytest.fixture
def bench(tmp_path):
    """A testbench with a space in its path, like many Windows folders."""
    uvm = tmp_path / "my designs" / "m" / "uvm"
    (uvm / "tb").mkdir(parents=True)
    (uvm / "sim").mkdir()
    (uvm / "sim/filelist.f").write_text("-i ../tb\n../tb/m_tb_top.sv\n")
    (uvm / "tb/m_tb_top.sv").write_text("module m_tb_top; endmodule\n")
    (uvm / "tb/m_test_lib.svh").write_text("""
        class m_base_test extends uvm_test;
        class m_smoke_test extends m_base_test;
        class m_random_test extends m_base_test;
        // class m_old_test extends m_base_test;""")
    return uvm


@pytest.fixture
def tools(tmp_path, monkeypatch):
    """Put stand-ins for xvlog, xelab and xsim first on the path."""
    folder = tmp_path / "bin"
    folder.mkdir()

    def make(xsim, xvlog="exit 0"):
        for name, body in (("xvlog", xvlog), ("xelab", "exit 0"), ("xsim", xsim)):
            (folder / name).write_text(f'#!/bin/bash\necho "$0 $*" >> "{tmp_path}/calls"\n{body}\n')
            (folder / name).chmod(0o755)
        monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
        return lambda: (tmp_path / "calls").read_text()
    return make


posix = pytest.mark.skipif(os.name == "nt", reason="the stand-ins are bash scripts")


def printing(text):
    return f"cat <<'EOF'\n{text}EOF"


@posix
def test_runs_every_test_and_seed(bench, tools, tmp_path, capsys):
    calls = tools(printing(log()))
    out = tmp_path / "out"
    assert run.main([str(bench.parent), "--seeds", "2", "--seed", "5", "-o", str(out)]) == 0
    assert calls().count("xvlog") == 1
    assert "-testplusarg UVM_TESTNAME=m_random_test -sv_seed 6" in calls()
    data = json.loads((out / "results.json").read_text())
    assert [(r["test"], r["seed"]) for r in data["results"]] == [
        ("m_smoke_test", 5), ("m_smoke_test", 6), ("m_random_test", 5), ("m_random_test", 6)]
    page = (out / "report.html").read_text()
    assert "4 passed" in page and "m_random_test_6.log" in page
    assert "4 passed" in capsys.readouterr().out


@posix
@pytest.mark.parametrize("text, code", [
    (log("FAILED", 1, SCB.format(1, 0)), 1),
    (log("INCOMPLETE: no model for q"), 3),
    ("nothing useful\n", 1),
])
def test_exit_codes(bench, tools, tmp_path, text, code):
    tools(printing(text))
    assert run.main([str(bench), "-t", "smoke", "-o", str(tmp_path / "o")]) == code


@posix
def test_build_failure_is_reported_for_every_test(bench, tools, tmp_path):
    calls = tools(printing(log()), xvlog="echo 'ERROR: [VRFC 10-1] syntax <error>'; exit 1")
    assert run.main([str(bench), "-o", str(tmp_path / "o")]) == 1
    assert "xelab" not in calls() and "xsim" not in calls()
    data = json.loads((tmp_path / "o/results.json").read_text())
    assert [r["verdict"] for r in data["results"]] == ["ERROR", "ERROR"]
    assert "syntax <error>" in data["results"][0]["message"]
    assert "syntax &lt;error&gt;" in (tmp_path / "o/report.html").read_text()


@posix
def test_timeout_stops_the_whole_process_tree(bench, tools, tmp_path):
    tools(f"(sleep 3; touch '{tmp_path}/survived') & sleep 30")
    start = time.monotonic()
    assert run.main([str(bench), "-t", "smoke", "--timeout", "1", "-o", str(tmp_path / "o")]) == 1
    assert time.monotonic() - start < 3
    time.sleep(3)
    assert not (tmp_path / "survived").exists()


@pytest.mark.parametrize("arguments, message", [
    (["nowhere"], "not a generated testbench"),
    (["BENCH", "BENCH"], "listed twice"),
    (["BENCH", "-t", "old"], "It has: m_smoke_test, m_random_test"),
    (["BENCH", "--simulator", "vivado", "--vivado", "nowhere"], "was not found"),
])
def test_setup_mistakes(bench, arguments, message, capsys):
    arguments = [str(bench) if a == "BENCH" else a for a in arguments]
    assert run.main(arguments) == 2
    assert message in capsys.readouterr().err


def test_runs_without_installed_packages():
    """The PC with Vivado needs only Python, so nothing else may be imported."""
    code = ("import sys, uvmgen.run; "
            "print([m for m in ('yaml', 'jinja2', 'pyslang') if m in sys.modules])")
    done = subprocess.run([sys.executable, "-S", "-c", code], cwd=REPO,
                          stdout=subprocess.PIPE, universal_newlines=True)
    assert done.stdout.strip() == "[]"


def test_windows_script(tmp_path, monkeypatch):
    """Runs on Linux too, so that every Python version covers this part."""
    settings = tmp_path / "2024.1/settings64.bat"
    settings.parent.mkdir()
    settings.write_text("")
    monkeypatch.setattr(simulators, "WINDOWS", True)
    script = simulators.Vivado(str(settings.parent)).simulate("m", "m_smoke_test", 7, tmp_path / "m_smoke_test_7", 3)
    assert script.name == "m_smoke_test_7.bat"
    assert script.read_bytes().decode().split("\r\n") == [
        "@echo off", f'call "{settings}"',
        'call xsim m_sim -R -testplusarg "UVM_TESTNAME=m_smoke_test" '
        '-testplusarg "UVMGEN_BUG=3" -sv_seed 7',
        "if errorlevel 1 exit /b 1", "exit /b 0", ""]


def test_every_verdict_has_a_colour():
    from uvmgen.report import STYLE
    assert all(f"--{v}:" in STYLE for v in results.VERDICTS)


@posix
def test_stopping_the_tool_stops_the_simulator(bench, tools, tmp_path):
    tools(f"(sleep 3; touch '{tmp_path}/survived') & touch '{tmp_path}/started'; sleep 30")
    tool = subprocess.Popen([sys.executable, "-m", "uvmgen.run", str(bench), "-t", "smoke",
                             "-o", str(tmp_path / "o")], cwd=REPO)
    while not (tmp_path / "started").exists():
        time.sleep(0.05)
    tool.terminate()
    assert tool.wait(2) == 130
    time.sleep(3.2)
    assert not (tmp_path / "survived").exists()


@posix
@pytest.mark.parametrize("solver", [True, False])
def test_verilator_without_a_solver_gives_a_warning(tmp_path, monkeypatch, capsys, solver):
    names = ["verilator", "z3"] if solver else ["verilator"]
    for name in names:
        (tmp_path / name).write_text("#!/bin/sh\necho Verilator 5.055\n")
        (tmp_path / name).chmod(0o755)
    (tmp_path / "uvm_pkg.sv").write_text("")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + "/bin" if solver else str(tmp_path))
    monkeypatch.delenv("VERILATOR_SOLVER", raising=False)
    simulators.Verilator(str(tmp_path)).clean()
    assert ("z3" in capsys.readouterr().err) is not solver
