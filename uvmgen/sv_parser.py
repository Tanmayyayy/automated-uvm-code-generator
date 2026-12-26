"""Reads a SystemVerilog module with slang and fills in a Config."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import pyslang
from pyslang import ast, parsing, syntax

from uvmgen.config import Config, Parameter, Port

CLOCK_NAME = re.compile(r"\w*(clk|clock)\d*(_i|_in)?", re.IGNORECASE)
RESET_NAME = re.compile(r"\w*(rst|reset)(?P<low>_?[nb])?(_?i|_in)?", re.IGNORECASE)

# A parameter without a default is reported by elaborate() in clearer words. A
# file without a timescale matters to the simulator, not to the ports.
IGNORED_ERRORS = (pyslang.Diags.InvalidTopModule, pyslang.Diags.MissingTimeScale)


class ParseError(Exception):
    """The RTL can't be read, or uses something the generator can't handle."""


@dataclass
class ParseResult:
    config: Config
    notes: dict[str, str] = field(default_factory=dict)   # comments for the config
    warnings: list[str] = field(default_factory=list)


def parse(files: list[Path], module: str | None = None) -> ParseResult:
    """Read `module` from `files`, which are listed in compile order."""
    _, body, warnings = elaborate(files, module)
    notes = {}
    ports = _read_ports(body, notes)
    parameters = _read_parameters(body, ports)
    config = Config(module=body.definition.name, files=[str(f) for f in files],
                    ports=ports, parameters=parameters, imports=_read_imports(body))
    _find_clock_and_reset(body, config, notes, warnings)
    return ParseResult(config, notes, warnings)


# ------------------------------------------------------------ elaboration

def _compile(trees, top: str | None = None):
    options = ast.CompilationOptions()
    # Common in real Verilog, and it doesn't affect the ports.
    options.flags |= ast.CompilationFlags.AllowUseBeforeDeclare
    if top:
        options.topModules = {top}
    compilation = ast.Compilation(pyslang.Bag([options]))
    for tree in trees:
        compilation.addSyntaxTree(tree)
    return compilation


def elaborate(files: list[Path], module: str | None = None):
    """Return the source manager, the elaborated body of the module and any warnings."""
    # The default source manager remembers files, so a second read in the same
    # process would miss edits. A new one always reads from disk.
    manager = pyslang.SourceManager()
    trees = []
    for path in files:
        if not Path(path).is_file():
            raise ParseError(f"{path} was not found")
        trees.append(syntax.SyntaxTree.fromFile(str(path), manager))

    names = sorted(d.name for d in _compile(trees).getDefinitions()
                   if d.definitionKind == ast.DefinitionKind.Module)
    if module is None:
        # Use the only module, or the only one that no other module uses.
        tops = names
        if len(names) > 1:
            tops = [i.definition.name for i in _compile(trees).getRoot().topInstances]
        if len(tops) == 1:
            module = tops[0]
        elif names:
            raise ParseError("choose a module with --module: "
                             + ", ".join(sorted(tops) or names))
    elif module not in names:
        raise ParseError(f"module {module} was not found. "
                         f"Modules in these files: {', '.join(names) or 'none'}")

    compilation = _compile(trees, module)
    warnings = _check_diagnostics(compilation)
    if module is None:
        raise ParseError("there is no module in these files")
    instances = list(compilation.getRoot().topInstances)
    if not instances:
        raise ParseError(f"{module} has a parameter with no default value. "
                         "Give it one, so that the port widths are known")
    return manager, instances[0].body, warnings


def _check_diagnostics(compilation) -> list[str]:
    manager = compilation.sourceManager
    errors, warnings = [], []
    engine = pyslang.DiagnosticEngine(manager)
    for diag in compilation.getAllDiagnostics():
        if not diag.isError():
            continue
        if diag.code == pyslang.Diags.UnknownModule:
            # The ports are still readable, but a simulation needs the file.
            warnings.append(f"module {diag.args[0]} is used but its file is not listed. "
                            "Add it to files in the config before simulating")
        elif diag.code not in IGNORED_ERRORS:
            errors.append(f"{manager.getFileName(diag.location)}:"
                          f"{manager.getLineNumber(diag.location)}: "
                          f"{engine.formatMessage(diag)}")
    if errors:
        raise ParseError("\n".join(errors))
    return list(dict.fromkeys(warnings))


# ------------------------------------------------------------ source text

def tokens(node):
    for child in node:
        if isinstance(child, parsing.Token):
            yield child
        elif child is not None:
            yield from tokens(child)


def source_text(node) -> str:
    """The code of a syntax node on one line, without comments.

    Comments and spaces are not tokens: slang stores them as "trivia" on the
    token that follows, so building the text from tokens drops them.
    """
    if node is None:
        return ""
    text = ""
    for token in tokens(node):
        text += (" " if text and list(token.trivia) else "") + token.rawText
    return re.sub(r"\[\s+", "[", text).strip()


# ------------------------------------------------------ ports, parameters

def _read_ports(body, notes) -> list[Port]:
    directions = {ast.ArgumentDirection.In: "input", ast.ArgumentDirection.Out: "output"}
    ports = []
    for symbol in body.portList:
        if not isinstance(symbol, ast.PortSymbol):
            raise ParseError(f"port {symbol.name}: interface and grouped ports "
                             "are not supported yet")
        if symbol.direction not in directions:
            raise ParseError(f"port {symbol.name}: only input and output ports "
                             "are supported yet")
        inner = symbol.internalSymbol
        if inner is None or inner.name != symbol.name:
            raise ParseError(f"port {symbol.name}: renamed ports such as "
                             ".name(signal) are not supported yet")

        type_text = source_text(inner.declaredType.typeSyntax)
        if not type_text or type_text.startswith(("[", "signed", "unsigned")):
            type_text = f"logic {type_text}".strip()   # `input [7:0] a` is legal
        dims = " ".join(source_text(d) for d in inner.syntax.dimensions
                        if not isinstance(d, parsing.Token))
        ports.append(Port(symbol.name, directions[symbol.direction], type_text, dims))

        element = symbol.type
        while element.isUnpackedArray:
            element = element.elementType
        if element.bitWidth > 1:
            each = " each" if dims else ""
            notes["port " + symbol.name] = f"{element.bitWidth} bits{each}"
    if not ports:
        raise ParseError(f"{body.definition.name} has no ports")
    return ports


def _read_parameters(body, ports) -> list[Parameter]:
    found = []
    for symbol in body.parameters:
        if isinstance(symbol, ast.TypeParameterSymbol):
            type_text = "type"
            value = source_text(symbol.syntax.assignment.type)
        else:
            type_text = source_text(symbol.declaredType.typeSyntax)
            value = source_text(symbol.syntax.initializer.expr)
        found.append(Parameter(symbol.name, value, type_text, symbol.isLocalParam))

    # Localparams are mostly internal. Keep only the ones that a port's type
    # needs, directly or through another localparam. Going backwards works
    # because a constant is declared before it is used.
    used = " ".join(f"{p.type} {p.dims}" for p in ports)
    kept = []
    for param in reversed(found):
        if not param.local or re.search(rf"\b{re.escape(param.name)}\b", used):
            kept.append(param)
            used += f" {param.type} {param.value}"
    return kept[::-1]


def _read_imports(body) -> list[str]:
    """Imports in the module header, and those above the module in its file."""
    imports = [source_text(member.syntax) for member in body.compilationUnit
               if isinstance(member, (ast.WildcardImportSymbol, ast.ExplicitImportSymbol))]
    for declaration in body.definition.syntax.header.imports:
        imports += [source_text(item) for item in declaration.items
                    if not isinstance(item, parsing.Token)]
    return list(dict.fromkeys(imports))


# -------------------------------------------------------- clock and reset

def _edge_lists(body) -> list[dict[str, ast.EdgeKind]]:
    """The signals and edges in each `always @(...)` that uses an edge."""
    lists = []

    def visit(symbol):
        if not isinstance(symbol, ast.ProceduralBlockSymbol):
            return
        timing = getattr(symbol.body, "timing", None)
        edges = {}
        for event in getattr(timing, "events", [timing]):
            name = getattr(getattr(getattr(event, "expr", None), "symbol", None), "name", None)
            if name and event.edge != ast.EdgeKind.None_:
                edges[name] = event.edge
        if edges:
            lists.append(edges)

    body.visit(visit)
    return lists


def _find_clock_and_reset(body, config: Config, notes, warnings) -> None:
    """Guess both from how the RTL uses the ports, and from their names."""
    single_bit = [p.name for p in body.portList
                  if p.direction == ast.ArgumentDirection.In and p.type.bitWidth == 1]
    edge_lists = _edge_lists(body)
    alone = {name for edges in edge_lists if len(edges) == 1 for name in edges}
    edges = {name: edge for group in edge_lists for name, edge in group.items()}

    def clock_score(name):
        if RESET_NAME.fullmatch(name):
            return 0
        return 2 * bool(CLOCK_NAME.fullmatch(name)) + 2 * (name in alone) + (name in edges)

    clocks = sorted((n for n in single_bit if clock_score(n)), key=clock_score, reverse=True)
    if clocks:
        config.clock = clocks[0]
        notes["clock"] = _evidence(config.clock, edges)
        if edges.get(config.clock) == ast.EdgeKind.NegEdge:
            warnings.append(f"{config.clock} is used on its falling edge, "
                            "but the testbench samples on the rising edge")
        others = [n for n in clocks[1:] if CLOCK_NAME.fullmatch(n) or n in alone]
        if others:
            warnings.append("only one clock is supported. "
                            f"Chose {config.clock}, not {', '.join(others)}")

    # A second signal in an edge list is an asynchronous reset.
    resets = [n for n in single_bit if n != config.clock
              and (RESET_NAME.fullmatch(n) or (n in edges and n not in alone))]
    resets.sort(key=lambda n: n in edges, reverse=True)
    if resets:
        config.reset = resets[0]
        notes["reset"] = _evidence(config.reset, edges)
        if config.reset in edges:
            low = edges[config.reset] == ast.EdgeKind.NegEdge
            config.reset_async = config.reset not in alone
        else:
            low = bool(RESET_NAME.fullmatch(config.reset)["low"])
        config.reset_active = "low" if low else "high"
        if len(resets) > 1:
            warnings.append("only one reset is supported. "
                            f"Chose {config.reset}, not {', '.join(resets[1:])}")


def _evidence(name: str, edges) -> str:
    if name not in edges:
        return "guessed from the name"
    words = {ast.EdgeKind.PosEdge: "posedge", ast.EdgeKind.NegEdge: "negedge"}
    return f"the RTL uses {words.get(edges[name], 'both edges of')} {name}"
