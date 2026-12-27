"""Drives the real window with a Tcl script. Needs wish and a display.

On a machine without a display: xvfb-run pytest tests/test_gui.py
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from uvmgen import gui
from test_run import SCB, log, posix, printing, tools  # noqa: F401

REPO = Path(__file__).parent.parent
RTL = """module m #(parameter int W = 4) (
    input logic clk, input logic tick, input logic rst_n, input logic [W-1:0] a,
    output logic [W-1:0] y);
  always_ff @(posedge clk or negedge rst_n) if (!rst_n) y <= '0; else y <= a;
endmodule
"""

# Procedures for the scripts below.
DRIVER = """
proc fail {text} {
    puts stderr "$text\\n[.bottom.log get 1.0 end]"
    destroy .
    error $text
}
proc check {condition} {
    if {![uplevel 1 [list expr $condition]]} {fail "failed: $condition"}
}
proc idle {} { while {$::job(channel) ne ""} {vwait ::job(channel)}; update }
proc press {button} {
    if {[$button instate disabled]} {fail "$button is disabled"}
    $button invoke
}
proc bgerror {text} { fail "$text\\n$::errorInfo" }
rename tk_messageBox {}
proc tk_messageBox {args} { lappend ::asked $args; return yes }
set asked {}
"""


def can_open_windows():
    if not shutil.which("wish"):
        return False
    return subprocess.run(["wish"], input="exit", text=True, capture_output=True).returncode == 0


needs_display = pytest.mark.skipif(not can_open_windows(), reason="needs wish and a display")


@pytest.fixture(params=["wish", "tkinter"])
def window(request, tmp_path, monkeypatch):
    """Run steps in the window, in both programs that can show it."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "settings"))
    if request.param == "tkinter":
        pytest.importorskip("tkinter")

    def run(steps, config="", python=sys.executable):
        script = tmp_path / "steps.tcl"
        script.write_text(f"set argv [list {{{python}}} {{{REPO}}} {{{config}}}]\n"
                          f"source {{{gui.SCRIPT}}}\n{DRIVER}\nidle\n{steps}\n"
                          "puts {all steps done}\ndestroy .\n")
        command = ["wish", str(script)]
        if request.param == "tkinter":
            command = [sys.executable, "-c", "import pathlib, sys, tkinter\n"
                       "from uvmgen import gui\ngui.SCRIPT = pathlib.Path(sys.argv[1])\n"
                       "gui._run_in_python(tkinter, [])", str(script)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=90, cwd=REPO)
        assert "all steps done" in result.stdout, result.stderr
    return run


@pytest.fixture
def design(tmp_path):
    folder = tmp_path / "my design"
    (folder / "rtl").mkdir(parents=True)
    (folder / "rtl/m.sv").write_text(RTL)
    return folder


CREATE = """
press .top.new
add_files [list {%s}]
check {[file tail $new_config] eq "m.yaml" && [file tail [file dirname $new_config]] eq "my design"}
press .new.f.buttons.create
idle
check {![winfo exists .new]}
"""


@posix
@needs_display
def test_the_whole_flow(window, design, tools):                         # noqa: F811
    (design / "sim").mkdir()            # the design has scripts of its own
    fails = printing(log("FAILED", 1, SCB.format(5, 0)))
    tools(f'case "$*" in *UVMGEN_BUG=1*) {fails}\n;; *) {printing(log())}\n;; esac')
    window(CREATE % (design / "rtl/m.sv") + """
        check {$design(module) eq "m" && $form(clock) eq "clk" && $form(reset) eq "rst_n"}
        check {[llength [.tabs.config.ports.table children {}]] == 5 && !$dirty}

        # Edit and save.
        .tabs.config.parameters.table selection set W
        update
        set form(value) 8
        set form(period) 5
        check {$dirty}
        press .tabs.config.buttons.save
        idle
        check {!$dirty}
        open_config $design(config)
        idle
        check {$form(period) == 5 && [dict get $values W] == 8}

        # A mistake keeps the form as it is.
        set form(clock) rst_n
        press .tabs.config.buttons.save
        idle
        check {$dirty && [string match "*clock and reset are both rst_n*" [.bottom.log get 1.0 end]]}
        set form(clock) clk

        # Generate saves first.
        press .tabs.testbench.buttons.generate
        idle
        check {!$dirty}
        check {[llength [.tabs.testbench.results.table children {}]] > 14}
        check {[.tabs.tests.options.tests get 0 end] eq "m_smoke_test m_random_test m_reset_test"}

        set setting(simulator) vivado
        .tabs.tests.options.tests selection set 0
        set option(seeds) 2
        press .tabs.tests.options.run
        idle
        set rows [.tabs.tests.results.table children {}]
        check {[llength $rows] == 2 && $test_summary eq "2 passed"}
        check {[.tabs.tests.results.table set [lindex $rows 1] verdict] eq "PASSED"}
        check {[file exists [dict get $logs [lindex $rows 1]]]}
        check {[file tail [dict get $reports runs]] eq "report.html"}

        press .tabs.bugs.options.inject
        idle
        set table .tabs.bugs.results.table
        set count [llength [$table children {}]]
        check {$count > 3}
        set option(seeds) 1
        press .tabs.bugs.options.score
        idle
        check {[llength [$table children {}]] == $count}
        lassign [$table children {}] first second
        check {[$table set $first result] eq "caught" && [$table set $first by] eq "m_smoke_test"}
        check {[$table set $second result] eq "missed"}
        check {[string match "m: caught 1 of $count bugs*" $bug_summary]}

        # Mark a missed bug, which injects again.
        $table selection set $first
        update
        check {[.tabs.bugs.options.mark instate disabled]}
        $table selection set $second
        update
        press .tabs.bugs.options.mark
        set mark_reason {it is only "a test"}
        press .mark.f.save
        idle
        check {[$table set $second result] eq "marked"}
        check {[string match {*it is only "a test"*} [dict get $details $second]]}
        """)


@posix
@needs_display
def test_the_window_stays_usable_and_stop_works(window, design, tools, tmp_path):   # noqa: F811
    tools(f"echo $$ > '{tmp_path}/pid'; exec sleep 50")
    window(CREATE % (design / "rtl/m.sv") + """
        press .tabs.testbench.buttons.generate
        idle
        set setting(simulator) vivado
        press .tabs.tests.options.run
        set ticks 0
        proc tick {} { incr ::ticks; after 20 tick }
        tick
        after 2500 {set ready 1}
        vwait ready
        check {$ticks > 50 && $job(channel) ne ""}
        check {[.tabs.tests.options.run instate disabled]}
        .tabs select .tabs.config
        set form(period) 7
        check {$dirty}
        set begin [clock milliseconds]
        press .top.stop
        idle
        check {[clock milliseconds] - $begin < 8000}
        check {[string match "*: stopped" $status]}
        check {![.tabs.tests.options.run instate disabled]}
        """)
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


@needs_display
def test_a_mistake_in_the_rtl(window, design):
    (design / "rtl/m.sv").write_text(RTL.replace("y <= a", "y <= nothing"))
    window("""
        press .top.new
        add_files [list {%s}]
        press .new.f.buttons.create
        idle
        check {[winfo exists .new] && $design(config) eq ""}
        check {[string match "*nothing*" [.bottom.log get 1.0 end]]}
        """ % (design / "rtl/m.sv"))


@needs_display
def test_without_the_packages(window, design, tmp_path):
    """Running and scoring must stay possible next to Vivado."""
    window(CREATE % (design / "rtl/m.sv") + "press .tabs.testbench.buttons.generate\nidle")
    bare = tmp_path / "python"
    bare.write_text(f'#!/bin/bash\nexec "{sys.executable}" -S "$@"\n')
    bare.chmod(0o755)
    window("""
        check {[winfo ismapped .packages] && [winfo ismapped .tabs.config.missing]}
        check {[string match "*without the packages*" [.bottom.log get 1.0 end]]}
        check {![string match "*Traceback*" [.bottom.log get 1.0 end]]}
        check {[.top.new instate disabled]}
        check {[.tabs.testbench.buttons.generate instate disabled]}
        check {![.tabs.tests.options.run instate disabled]}
        check {[.tabs.tests.options.tests size] == 3}
        # As if they were installed now.
        set python {%s}
        check_packages
        open_config $design(config)
        idle
        check {![winfo ismapped .packages] && ![winfo ismapped .tabs.config.missing]}
        check {$design(module) eq "m"}
        """ % sys.executable, design / "m.yaml", bare)


@needs_display
def test_remembers_the_last_design(window, design):
    window(CREATE % (design / "rtl/m.sv") + "set setting(uvm) {/some where}\nsave_settings")
    window('check {$design(module) eq "m" && $setting(uvm) eq "/some where"}')


def test_an_empty_alias_is_not_used(tmp_path, monkeypatch):
    """Python from the Microsoft Store, whose sys.executable Tcl can't start."""
    alias, store = tmp_path / "python.exe", tmp_path / "Program Files"
    alias.write_bytes(b"")
    monkeypatch.setattr(gui.sys, "executable", str(alias))
    monkeypatch.setattr(gui.sys, "base_prefix", str(store))
    assert gui.python_program() == str(alias)           # an empty file means nothing here
    monkeypatch.setattr(gui, "WINDOWS", True)
    assert gui.python_program() == os.path.join(str(store), "python.exe")
    alias.write_bytes(b"MZ")
    assert gui.python_program() == str(alias)


def test_the_launcher_needs_no_packages():
    code = ("import sys, uvmgen.gui; "
            "sys.exit(any(m in sys.modules for m in ('yaml', 'jinja2', 'pyslang')))")
    assert subprocess.run([sys.executable, "-S", "-c", code], cwd=REPO).returncode == 0
