import hashlib
import json
from pathlib import Path

import pytest

from uvmgen.cli import main
from uvmgen.inject import INFO_FILE
from uvmgen.sv_parser import parse

EXAMPLES = Path(__file__).parent.parent / "examples"


def make(tmp_path, body, ports="input logic clk, input logic [3:0] a, b, output logic [3:0] y",
         before=""):
    """A design with a generated testbench. Returns its config file."""
    (tmp_path / "rtl").mkdir(exist_ok=True)
    rtl = tmp_path / "rtl/m.sv"
    rtl.write_text(f"{before}module m ({ports});\n{body}\nendmodule\n", encoding="utf-8")
    config = tmp_path / "m.yaml"
    assert main(["parse", str(rtl), "-m", "m", "-o", str(config), "--force"]) == 0
    assert main(["generate", str(config)]) == 0
    return config


def inject(config, *options, code=0):
    assert main(["inject", str(config), *options]) == code
    if code == 0:
        return json.loads((config.parent / "bugs" / INFO_FILE).read_text())["bugs"]


def changes(bugs):
    return [(b["before"], b["after"]) for b in bugs]


def hashes(folder):
    return {p.relative_to(folder): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in folder.rglob("*") if p.is_file() and "bugs" not in p.parts}


@pytest.mark.parametrize("code, expected", [
    ("assign y = a == b;", [("a == b", "a != b")]),
    ("assign y = a < b;", [("a < b", "a <= b")]),
    ("assign y = a - b;", [("a - b", "a + b")]),
    ("assign y = ~a;", [("~a", "a")]),
    ("assign y = !a;", [("!a", "a")]),
    ("assign y = |a;", [("|a", "&a")]),
    ("assign y = $signed(a) >>> b;", [("$signed(a) >>> b", "$signed(a) >> b")]),
    ("assign y = a && b;", [("a && b", "a || b"), ("a && b", "a"), ("a && b", "b")]),
    ("assign y = a ? a : b;", [("a ? a : b", "a ? b : a")]),
    ("assign y = a[1] ? 4'd2 : 'x;", [("a[1] ? 4'd2 : 'x", "a[1] ? 'x : 4'd2"), ("1", "2"),
                                      ("4'd2", "4'd3")]),
    ("assign y = 4'hF;", [("4'hF", "4'h0")]),
    ("assign y = 4'b0_111;", [("4'b0_111", "4'b1000")]),
    ("assign y = 7;", [("7", "8")]),
    ("assign y = 'x;", []),
    ("wire [3:0] n = a ^ b; assign y = n;", [("a ^ b", "a | b")]),
    ("always_ff @(posedge clk) y <= a;", [("y <= a;", "(removed)")]),
    ("always_ff @(posedge clk) y <= y;", []),
    ("always_comb y = a;", []),
    ("always_comb if (a) y = b; else y = a;", [("if (a)", "if (!(a))")]),
    # Changing the operator is the same as negating the condition.
    ("always_comb if (a == b) y = b; else y = a;", [("a == b", "a != b")]),
    # Constants that have to stay constant.
    ("assign y = {2{a[3-1:0+1]}};", []),
    ("localparam int N = 3 + 1; logic [N-1:0] n; assign y = n;", []),
    ("always_comb case (a) 1, 2: y = b; default: y = a; endcase", []),
    ("initial y = 1 + 2;", []),
    # Code that this configuration never uses.
    ("if (1 == 2) begin assign y = a + b; end", []),
])
def test_kinds_of_bugs(tmp_path, code, expected):
    assert changes(inject(make(tmp_path, code))) == expected


def test_every_bug_can_be_chosen_in_one_copy(tmp_path):
    config = make(tmp_path, "assign y = a + (b & 4'd1);")
    assert changes(inject(config)) == [
        ("a + (b & 4'd1)", "a - (b & 4'd1)"), ("b & 4'd1", "b | 4'd1"), ("4'd1", "4'd2")]
    copy = (tmp_path / "bugs/rtl/m.sv").read_text()
    assert ("assign y = (uvmgen_bug == 1 ? (a - (b & 4'd1)) : (a + ((uvmgen_bug == 2 ? (b | 4'd1) "
            ": (b & (uvmgen_bug == 3 ? (4'd2) : (4'd1)))))));") in copy
    assert '$value$plusargs("UVMGEN_BUG=%d", uvmgen_bug)' in copy


def test_a_removed_assignment_keeps_the_else(tmp_path):
    inject(make(tmp_path, "always_ff @(posedge clk) if (a) y <= a; else y <= b;"))
    copy = (tmp_path / "bugs/rtl/m.sv").read_text()
    assert "begin if (uvmgen_bug != 2) y <= a; end else begin if (uvmgen_bug != 3) y <= b; end" \
        in copy


@pytest.mark.parametrize("name", ["sync_fifo", "alu"])
def test_examples_and_the_originals_stay_untouched(tmp_path, name, capsys):
    before = hashes(EXAMPLES / name)
    assert main(["inject", str(EXAMPLES / name / f"{name}.yaml"), "-o", str(tmp_path / "b"),
                 "--list"]) == 0
    assert hashes(EXAMPLES / name) == before
    assert f"{name}.sv:" in capsys.readouterr().out
    files = (tmp_path / "b/uvm/sim/filelist.f").read_text().split()[2:]
    paths = [(tmp_path / "b/uvm/sim" / f).resolve() for f in files]
    assert all(p.is_file() and tmp_path in p.parents for p in paths)     # nothing outside
    info = json.loads((tmp_path / "b" / INFO_FILE).read_text())
    assert len({b["key"] for b in info["bugs"]}) == len(info["bugs"]) > 40
    parse([p for p in paths if p.parent.name == "rtl"], name)            # it still compiles


def test_submodules_macros_and_comments(tmp_path):
    before = ("`define ADD(p, q) p + q\n"
              "module sub(input logic [3:0] p, output logic [3:0] q);\n"
              "  assign q = p /* caf\u00e9 */ - 4'd1;\nendmodule\n"
              "module unused(output logic q); assign q = 1'b0; endmodule\n")
    config = make(tmp_path, "logic [3:0] n; sub s1(.p(a), .q(n)); sub s2(.p(b), .q());\n"
                            "assign y = `ADD(n, 1);", before=before)
    bugs = inject(config)
    # Two copies of `sub` share its code, and text from a macro can't be changed.
    assert changes(bugs) == [("p - 4'd1", "p + 4'd1"), ("4'd1", "4'd2")]
    assert (bugs[0]["line"], bugs[0]["code"]) == (3, "assign q = p /* caf\u00e9 */ - 4'd1;")


def test_a_change_that_does_not_compile_is_left_out(tmp_path, capsys):
    # The index of a generate block has to be constant.
    config = make(tmp_path, "for (genvar i = 0; i < 2; i++) begin : g logic [3:0] n; "
                            "assign n = a; end\nassign y = g[1].n ^ b;")
    assert changes(inject(config)) == [("g[1].n ^ b", "g[1].n | b")]
    assert "left out 1 changes that do not compile" in capsys.readouterr().out


def test_included_files_are_copied(tmp_path):
    (tmp_path / "rtl/inc").mkdir(parents=True)
    (tmp_path / "rtl/inc/defs.v").write_text("`define ONE 4'd1\n")
    config = make(tmp_path, "assign y = a + `ONE;", before='`include "inc/defs.v"\n')
    inject(config)
    assert (tmp_path / "bugs/rtl/inc/defs.v").is_file()


def test_files_with_the_same_name_stay_apart(tmp_path):
    for folder, text in (("p", "package p; localparam int P = 1; endpackage"),
                         ("q", "module m import p::*; (input logic a, output logic y); "
                               "assign y = !a; endmodule")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "m.sv").write_text(text)
    config = tmp_path / "m.yaml"
    assert main(["parse", str(tmp_path / "p/m.sv"), str(tmp_path / "q/m.sv"), "-o",
                 str(config)]) == 0
    assert main(["generate", str(config)]) == 0
    assert len(inject(config)) == 1
    assert "../../rtl/2/m.sv" in (tmp_path / "bugs/uvm/sim/filelist.f").read_text()


def test_keys_survive_other_edits_and_marks_are_kept(tmp_path, capsys):
    config = make(tmp_path, "assign y = a + b;")
    key = inject(config)[0]["key"]
    marks = tmp_path / "m.no_effect.yaml"
    marks.write_text(f'- {{bug: "{key}", reason: just a test}}\n')

    rtl = tmp_path / "rtl/m.sv"
    rtl.write_text("// a new line\n" + rtl.read_text())
    bug = inject(config)[0]
    assert (bug["key"], bug["line"], bug["no_effect"]) == (key, 3, "just a test")

    rtl.write_text(rtl.read_text().replace("a + b", "b + a"))
    capsys.readouterr()
    assert inject(config)[0]["no_effect"] == ""
    assert f"lists {key}, but there is no such bug" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["- 1234\n", "- {bug: a}\n", '- {bug: a, reason: ""}\n', "{\n"])
def test_marks_need_a_reason(tmp_path, text, capsys):
    config = make(tmp_path, "assign y = a + b;")
    (tmp_path / "m.no_effect.yaml").write_text(text)
    inject(config, code=1)
    assert "m.no_effect.yaml" in capsys.readouterr().err


def test_never_replaces_a_folder_of_someone_else(tmp_path, capsys):
    config = make(tmp_path, "assign y = a + b;")
    before = hashes(tmp_path)
    for folder in (tmp_path, tmp_path / "rtl", tmp_path / "uvm", tmp_path / "uvm/tb"):
        inject(config, "-o", str(folder), code=1)
    other = tmp_path / "other"
    other.mkdir()
    (other / "notes.txt").write_text("mine")
    inject(config, "-o", str(other), code=1)
    assert "was not made by this command" in capsys.readouterr().err
    assert (other / "notes.txt").read_text() == "mine"
    (other / "notes.txt").unlink()
    assert {k: v for k, v in hashes(tmp_path).items()} == before
    # Even with the marker, a folder with the original files is not replaced.
    (tmp_path / INFO_FILE).write_text("{}")
    inject(config, "-o", str(tmp_path), code=1)
    assert (tmp_path / "rtl/m.sv").is_file()


def test_the_file_list_has_to_use_the_design(tmp_path, capsys):
    config = make(tmp_path, "assign y = a + b;")
    listing = tmp_path / "uvm/sim/filelist.f"
    listing.write_text(listing.read_text().replace("../../rtl/m.sv", "../../rtl/other.sv"))
    inject(config, code=1)
    assert "does not list m.sv" in capsys.readouterr().err
