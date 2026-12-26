"""Puts bugs into a copy of a design, to find out which ones its tests catch.

All bugs go into one copy, so it has to be compiled only once. Each changed
place chooses between the bug and the original code while the simulation runs:

    assign full = (uvmgen_bug == 3 ? (count != 16) : (count == 16));

`+UVMGEN_BUG=3` on the simulator's command line turns on bug 3. Without it, the
copy behaves like the original. The original files are only read.
"""

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml
from pyslang import ast, parsing, syntax

from uvmgen.config import Config, ConfigError
from uvmgen.run import Testbench
from uvmgen.sv_parser import ParseError, elaborate, source_text

INCLUDE = re.compile(rb'^\s*`include\s+"([^"]+)"', re.MULTILINE)
INFO_FILE = "bugs.json"             # also marks a folder that may be replaced
DECLARATION = ("\nint uvmgen_bug = 0; "
               "initial void'($value$plusargs(\"UVMGEN_BUG=%d\", uvmgen_bug));")

K = syntax.SyntaxKind

# A bug is a small mistake that a person could make. None of them changes the
# width of an expression, because that would also change the code around it.
BINARY = {
    K.EqualityExpression: "!=", K.InequalityExpression: "==",
    K.LessThanExpression: "<=", K.LessThanEqualExpression: "<",
    K.GreaterThanExpression: ">=", K.GreaterThanEqualExpression: ">",
    K.AddExpression: "-", K.SubtractExpression: "+", K.MultiplyExpression: "+",
    K.LogicalAndExpression: "||", K.LogicalOrExpression: "&&",
    K.BinaryAndExpression: "|", K.BinaryOrExpression: "&", K.BinaryXorExpression: "|",
    K.LogicalShiftLeftExpression: ">>", K.LogicalShiftRightExpression: "<<",
    K.ArithmeticShiftLeftExpression: ">>>", K.ArithmeticShiftRightExpression: ">>",
}
REDUCTION = {K.UnaryBitwiseAndExpression: "|", K.UnaryBitwiseOrExpression: "&"}
REMOVED = (K.UnaryLogicalNotExpression, K.UnaryBitwiseNotExpression, K.UnaryMinusExpression)
# Negating one of these gives the same bug as changing its own operator.
NEGATED_BY_OPERATOR = (K.EqualityExpression, K.InequalityExpression,
                       K.UnaryLogicalNotExpression)

# Constants, timing and declarations, where a change would not compile or would
# not be a change in behaviour.
SKIPPED = (syntax.RangeSelectSyntax, syntax.TimingControlSyntax,
           syntax.DataDeclarationSyntax, syntax.ParameterDeclarationStatementSyntax,
           syntax.ImmediateAssertionStatementSyntax, syntax.ConcurrentAssertionStatementSyntax)


@dataclass
class Bug:
    id: int                         # the number for +UVMGEN_BUG
    key: str                        # stays the same when other lines change
    file: str
    line: int
    column: int
    code: str                       # the whole line
    before: str
    after: str
    no_effect: str = ""             # why it doesn't matter, written by a person


@dataclass
class _Edit:
    start: int                      # bytes in the file
    end: int
    before: str
    after: str
    code: str | None                # None removes the statement
    module: int                     # where the module's header ends


# ------------------------------------------------------------ finding places

def _next_literal(node) -> str | None:
    """The same number plus one, with the same width."""
    if node.kind == K.UnbasedUnsizedLiteralExpression:
        return {"'0": "'1", "'1": "'0"}.get(source_text(node))
    text = source_text(node).replace("_", "").replace(" ", "")
    if text.isdigit():
        return str(int(text) + 1)
    match = re.fullmatch(r"(\d*)'([sS]?)([bodhBODH])([0-9a-fA-F]+)", text)
    if not match:
        return None                 # has x, z or ?
    size, signed, base, digits = match.groups()
    letter = base.lower()
    value = int(digits, {"b": 2, "o": 8, "d": 10, "h": 16}[letter]) + 1
    if size:
        value %= 1 << int(size)
    shown = format(value, {"h": "x"}.get(letter, letter))
    if letter == "b" and size:
        shown = shown.zfill(int(size))
    return f"{size}'{signed}{base}{shown}"


def _without_parentheses(node):
    while node.kind == K.ParenthesizedExpression:
        node = node.expression
    return node


class _Finder:
    """Collects the possible bugs in one file."""

    def __init__(self, data: bytes, buffer):
        self.data = data
        self.buffer = buffer
        self.edits = []
        self.module = 0

    def span(self, node):
        """Start and end in the file, or None for code from a macro or an include."""
        start, end = node.sourceRange.start, node.sourceRange.end
        if start.buffer != self.buffer or end.buffer != self.buffer or start.offset >= end.offset:
            return None
        return start.offset, end.offset

    def text(self, start: int, end: int) -> str:
        return self.data[start:end].decode("utf-8", "surrogateescape")

    def add(self, node, after: str, code: str | None, before: str = "") -> None:
        span = self.span(node)
        if span:
            self.edits.append(_Edit(*span, before or source_text(node), after, code, self.module))

    def swap(self, node, token, new: str) -> None:
        """Replace one operator in an expression."""
        span, at = self.span(node), token.location
        if not span or at.buffer != self.buffer:
            return
        stop = at.offset + len(token.rawText.encode())
        code = self.text(span[0], at.offset) + new + self.text(stop, span[1])
        old = source_text(node)
        left = len(source_text(node[0])) if token.rawText != str(node[0]).strip() else 0
        place = old.index(token.rawText, left)
        self.add(node, old[:place] + new + old[place + len(token.rawText):], code)

    def keep(self, node, part) -> None:
        """Leave only one part of an expression."""
        span = self.span(part)
        if span:
            code = self.text(*span)
            if node.kind not in (K.UnaryBitwiseNotExpression, K.UnaryMinusExpression):
                code = f"!(!({code}))"          # still one bit wide
            self.add(node, source_text(part), code)

    def visit(self, node) -> None:
        if node is None or isinstance(node, (parsing.Token, *SKIPPED)):
            return
        kind = node.kind
        children = list(node)

        if kind in BINARY:
            self.swap(node, node.operatorToken, BINARY[kind])
            if kind in (K.LogicalAndExpression, K.LogicalOrExpression):
                self.keep(node, node.left)      # a condition that was forgotten
                self.keep(node, node.right)
        elif kind in REDUCTION:
            self.swap(node, node.operatorToken, REDUCTION[kind])
        elif kind in REMOVED:
            self.keep(node, node.operand)
        elif isinstance(node, (syntax.LiteralExpressionSyntax,
                               syntax.IntegerVectorExpressionSyntax)):
            new = _next_literal(node)
            if new:
                self.add(node, new, new)
            return
        elif kind == K.ConditionalExpression:
            self.swap_branches(node)
        elif kind == K.ConditionalStatement:
            self.negate(node)
        elif kind == K.ExpressionStatement:
            self.remove(node)

        # Leave out the parts that must stay constant or that name a signal.
        if isinstance(node, syntax.BinaryExpressionSyntax) and "Assignment" in kind.name:
            children = [node.right]
        elif kind == K.TimingControlExpression:
            children = [node.expr]
        elif kind == K.MultipleConcatenationExpression:
            children = [node.concatenation]
        elif kind == K.CastExpression:
            children = [node.right]
        elif isinstance(node, (syntax.ForLoopStatementSyntax, syntax.LoopStatementSyntax,
                               syntax.ForeachLoopStatementSyntax)):
            children = [node.statement]
        elif isinstance(node, syntax.StandardCaseItemSyntax):
            children = [node.clause]
        elif isinstance(node, syntax.PatternCaseItemSyntax):
            children = [node.statement]
        elif isinstance(node, syntax.AssignmentPatternItemSyntax):
            children = [node.expr]
        elif kind == K.InvocationExpression and node.left.kind == K.SystemName:
            if source_text(node.left) not in ("$signed", "$unsigned"):
                return
        for child in children:
            self.visit(child)

    def swap_branches(self, node) -> None:
        if _without_parentheses(self.condition(node) or node).kind in NEGATED_BY_OPERATOR:
            return
        spans = [self.span(n) for n in (node.predicate, node.left, node.right)]
        if all(spans):
            condition, left, right = (self.text(*s) for s in spans)
            self.add(node, f"{source_text(node.predicate)} ? {source_text(node.right)} : "
                           f"{source_text(node.left)}", f"{condition} ? {right} : {left}")

    @staticmethod
    def condition(node):
        """The condition of an if or a ?:, or None if it uses patterns."""
        parts = [c for c in node.predicate.conditions if not isinstance(c, parsing.Token)]
        return parts[0].expr if len(parts) == 1 and not parts[0].matchesClause else None

    def negate(self, node) -> None:
        condition = self.condition(node)
        if condition is None or _without_parentheses(condition).kind in NEGATED_BY_OPERATOR:
            return
        span = self.span(condition)
        if span:
            text = source_text(condition)
            self.add(condition, f"if (!({text}))", f"!({self.text(*span)})", f"if ({text})")

    def remove(self, node) -> None:
        """Remove a clocked assignment. Without `x = ...`, x could become a latch."""
        assignment = node.expr
        if assignment.kind == K.NonblockingAssignmentExpression \
                and source_text(assignment.left) != source_text(assignment.right):
            self.add(node, "(removed)", None)


def _places(body) -> list:
    """The syntax of every assign and always in the design that is really used."""
    found = {}

    def visit(symbol):
        if isinstance(symbol, ast.GenerateBlockSymbol) and symbol.isUninstantiated:
            return ast.VisitAction.Skip
        if isinstance(symbol, ast.ProceduralBlockSymbol):
            if symbol.procedureKind in (ast.ProceduralBlockKind.Initial,
                                        ast.ProceduralBlockKind.Final):
                return None
        elif isinstance(symbol, ast.NetSymbol):
            if symbol.initializer is None:
                return None
        elif not isinstance(symbol, ast.ContinuousAssignSymbol):
            return None
        node = symbol.syntax
        if node is not None:
            start = node.sourceRange.start
            # A module or a loop that is used twice has the same code twice.
            found.setdefault((start.buffer.id, start.offset), node)
        return None

    body.visit(visit)
    return [found[place] for place in sorted(found)]


def _header_end(node) -> int:
    while node.kind != K.ModuleDeclaration:
        node = node.parent
    semi = node.header.semi
    return semi.location.offset + 1


def find(files: list[Path], module: str) -> list[list[_Edit]]:
    """The possible bugs in each file, in the order of the code."""
    manager, body, _ = elaborate(files, module)
    index = {Path(f).resolve(): n for n, f in enumerate(files)}
    finders = {}
    for node in _places(body):
        start = node.sourceRange.start
        if not manager.isFileLoc(start):
            continue
        number = index.get(Path(manager.getFullPath(start.buffer)).resolve())
        if number is None:
            continue                            # an included file
        if number not in finders:
            finders[number] = _Finder(Path(files[number]).read_bytes(), start.buffer)
        finder = finders[number]
        finder.module = _header_end(node)
        finder.visit(node)
    return [sorted(finders[n].edits, key=lambda e: (e.start, -e.end)) if n in finders else []
            for n in range(len(files))]


# ------------------------------------------------------------ changing the copy

def apply(data: bytes, edits: list[tuple[int, _Edit]]) -> bytes:
    """Put numbered edits into the text of a file. Edits can be inside each other."""
    if not edits:
        return data
    groups = {}
    for number, edit in edits:
        groups.setdefault((edit.start, edit.end), []).append((number, edit))
    ranges = sorted(groups, key=lambda r: (r[0], -r[1]))
    headers = sorted({edit.module for _, edit in edits})

    def plain(start, end):
        """The original text, with the declaration after each module header."""
        parts = []
        for header in headers:
            if start < header <= end:
                parts += [data[start:header], DECLARATION.encode()]
                start = header
        return b"".join(parts) + data[start:end]

    def build(start, end, inside):
        result, position = b"", start
        while inside:
            first = inside[0]
            children = [r for r in inside[1:] if r[1] <= first[1]]
            inside = inside[1 + len(children):]
            result += plain(position, first[0]) + choose(first, children)
            position = first[1]
        return result + plain(position, end)

    def choose(place, children):
        original = build(*place, children)
        text = b""
        for number, edit in groups[place]:
            if edit.code is None:
                return b"begin if (uvmgen_bug != %d) %s end" % (number, original)
            code = edit.code.encode("utf-8", "surrogateescape")
            text += b"uvmgen_bug == %d ? (%s) : " % (number, code)
        return b"(" + text + b"(" + original + b"))"

    return build(0, len(data), ranges)


def _keys(config: Config, data: list[bytes], numbered) -> list[Bug]:
    """Name each bug after its line and its change, so that the name survives other edits."""
    bugs, seen = [], {}
    for file_number, edits in enumerate(numbered):
        for number, edit in edits:
            text = data[file_number]
            line_start = text.rfind(b"\n", 0, edit.start) + 1
            line = text[line_start:].split(b"\n", 1)[0].strip()
            file = Path(config.files[file_number]).name
            name = (file, line, edit.before, edit.after)
            seen[name] = seen.get(name, 0) + 1
            key = hashlib.sha256(repr((*name, seen[name])).encode()).hexdigest()[:8]
            bugs.append(Bug(number, key, file, text.count(b"\n", 0, edit.start) + 1,
                            edit.start - line_start + 1, line.decode("utf-8", "replace"),
                            edit.before, edit.after))
    return bugs


def _number(found: list[list[_Edit]], skip=()) -> list[list[tuple[int, _Edit]]]:
    numbered, number = [], 0
    for edits in found:
        numbered.append([])
        for edit in edits:
            if id(edit) not in skip:
                number += 1
                numbered[-1].append((number, edit))
    return numbered


# ------------------------------------------------------------ changes without effect

def no_effect_file(config_path: Path) -> Path:
    return config_path.with_name(f"{config_path.stem}.no_effect.yaml")


def read_no_effect(path: Path) -> dict[str, str]:
    """{bug: reason} for the changes that a person has marked as harmless."""
    if not path.is_file():
        return {}
    try:
        entries = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    except yaml.YAMLError as err:
        raise ConfigError(f"{path}: {err}") from None
    reasons = {}
    for entry in entries if isinstance(entries, list) else [entries]:
        if not isinstance(entry, dict) or set(entry) != {"bug", "reason"} or not entry["reason"]:
            raise ConfigError(f"{path}: each entry needs a bug and a reason, such as\n"
                              '  - {bug: "1a2b3c4d", reason: why no test can see it}')
        reasons[str(entry["bug"])] = str(entry["reason"]).strip()
    return reasons


def mark_no_effect(config_path: Path, key: str, reason: str) -> Path:
    """Add a bug to the changes that a person has marked as harmless."""
    path = no_effect_file(config_path)
    if key in read_no_effect(path):
        raise ConfigError(f"{path} already lists {key}")
    if not reason.strip():
        raise ConfigError("give the reason why no test can see this change")
    text = path.read_text(encoding="utf-8") if path.is_file() else \
        "# Injected bugs that no test can catch.\n"
    if not text.endswith("\n"):
        text += "\n"
    entry = f"- bug: {json.dumps(key)}\n  reason: {json.dumps(reason.strip(), ensure_ascii=False)}\n"
    path.write_text(text + entry, encoding="utf-8", newline="\n")
    return path


# ------------------------------------------------------------ writing the folder

def _relative(path: Path, folder: Path) -> str:
    try:
        return Path(os.path.relpath(path, folder)).as_posix()
    except ValueError:                          # another drive on Windows
        return path.as_posix()


def _copy_names(files: list[Path]) -> list[str]:
    """Where each RTL file goes. Files from several folders stay apart."""
    folders = list(dict.fromkeys(f.parent for f in files))
    if len(folders) == 1:
        return [f"rtl/{f.name}" for f in files]
    return [f"rtl/{folders.index(f.parent) + 1}/{f.name}" for f in files]


def _file_list(bench: Testbench, copies: dict[Path, str], sim: Path) -> str:
    """The testbench's own file list, with the copies instead of the RTL."""
    lines, used = [], set()
    for line in (bench.sim / "filelist.f").read_text(encoding="utf-8").splitlines():
        option, name = ("-i ", line[3:].strip()) if line.startswith("-i ") else ("", line.strip())
        if not name or name.startswith(("-", "+", "//", "#")):
            lines.append(line)
            continue
        path = (bench.sim / name).resolve()
        if path in copies:
            used.add(path)
            name = f"../../{copies[path]}"
        elif bench.folder / "tb" not in (path, *path.parents):
            name = _relative(path, sim)
        lines.append(option + name)
    missing = [p.name for p in copies if p not in used]
    if missing:
        raise ConfigError(f"{bench.sim / 'filelist.f'} does not list {', '.join(missing)}, "
                          "so it would test the original design")
    return "\n".join(lines) + "\n"


def _copy_includes(original: Path, copy: Path, output: Path) -> None:
    """Copy the files that `original` includes to the same place next to the copy."""
    for name in INCLUDE.findall(original.read_bytes()):
        name = name.decode("utf-8", "surrogateescape")
        source, target = original.parent / name, (copy.parent / name).resolve()
        if not source.is_file():
            continue                            # inside an `ifdef that is off, for example
        if output not in target.parents:
            raise ConfigError(f"{original.name} includes {name}, which is too far away to copy")
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            _copy_includes(source, target, output)


def _check_output(output: Path, originals: list[Path]) -> None:
    if any(output == p or output in p.parents for p in originals):
        raise ConfigError(f"{output} holds the original files. Choose another folder")
    if output.exists() and not (output / INFO_FILE).is_file() \
            and (not output.is_dir() or any(output.iterdir())):
        raise ConfigError(f"{output} exists and was not made by this command. "
                          "Choose another folder with -o")


@dataclass
class Injected:
    bugs: list[Bug]
    left_out: int                   # changes that do not compile
    unknown: list[str]              # marked as harmless, but not found any more


def inject(config: Config, config_path: Path, testbench: Path, output: Path) -> Injected:
    """Write a folder with a testbench and a copy of the RTL that holds all bugs."""
    files = [(config_path.parent / f).resolve() for f in config.files]
    output = output.resolve()
    bench = Testbench(testbench)
    if bench.module != config.module:
        raise ConfigError(f"{bench.folder} tests {bench.module}, not {config.module}")
    tb_files = sorted(p for p in (bench.folder / "tb").iterdir() if p.is_file())
    originals = [*files, *tb_files, bench.sim / "filelist.f"]
    _check_output(output, [*originals, config_path.resolve()])
    copies = dict(zip(files, _copy_names(files)))
    file_list = _file_list(bench, copies, output / "uvm/sim")

    data = [f.read_bytes() for f in files]
    found = find(files, config.module)
    reasons = read_no_effect(no_effect_file(config_path))

    if output.exists():
        shutil.rmtree(output)
    for folder in ("uvm/tb", "uvm/sim"):
        (output / folder).mkdir(parents=True)
    for path, copy in copies.items():
        (output / copy).parent.mkdir(parents=True, exist_ok=True)
        _copy_includes(path, output / copy, output)

    def write(numbered) -> None:
        for path, text, edits in zip(files, data, numbered):
            (output / copies[path]).write_bytes(apply(text, edits))

    def problem(numbered) -> str:
        """Why the copy with these bugs does not compile, or nothing."""
        write(numbered)
        try:
            elaborate([output / copies[f] for f in files], config.module)
        except ParseError as err:
            return str(err)
        return ""

    numbered, skip = _number(found), set()
    if problem(numbered):
        everything = {id(e) for edits in found for e in edits}
        reason = problem(_number(found, everything))
        if not reason:
            skip = {e for e in everything if problem(_number(found, everything - {e}))}
            numbered = _number(found, skip)
            reason = problem(numbered)
        if reason:
            shutil.rmtree(output)
            raise ParseError(f"the copy of the design does not compile:\n{reason}")

    bugs = _keys(config, data, numbered)
    for bug in bugs:
        bug.no_effect = reasons.pop(bug.key, "")
    for path in tb_files:
        shutil.copyfile(path, output / "uvm/tb" / path.name)
    (output / "uvm/sim/filelist.f").write_text(file_list, encoding="utf-8", newline="\n")
    watched = [*originals, *([no_effect_file(config_path).resolve()]
                             if no_effect_file(config_path).is_file() else [])]
    info = {"module": config.module,
            # To notice later that the copy is out of date.
            "made_from": {_relative(p, output): hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in watched},
            "bugs": [asdict(b) for b in bugs]}
    (output / INFO_FILE).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8",
                                    newline="\n")
    return Injected(bugs, len(skip), list(reasons))
