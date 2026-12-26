"""Writes the results of a run as a web page and as JSON."""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from html import escape
from pathlib import Path

from uvmgen.results import VERDICTS, Result

STYLE = """
:root { color-scheme: light dark; --line: #8884; --soft: #8882;
        --PASSED: #1a7f37; --FAILED: #cf222e; --INCOMPLETE: #9a6700;
        --ERROR: #cf222e; --TIMEOUT: #9a6700; }
@media (prefers-color-scheme: dark) {
  :root { --PASSED: #4ac26b; --FAILED: #ff7b72; --INCOMPLETE: #d4a72c;
          --ERROR: #ff7b72; --TIMEOUT: #d4a72c; } }
body { font: 15px/1.5 system-ui, sans-serif; max-width: 75rem; margin: 2rem auto; padding: 0 1rem; }
h1 { font-size: 1.5rem; margin-bottom: 0; }
h2 { font-size: 1.1rem; margin-top: 2rem; }
.info { opacity: .75; margin-top: .25rem; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: .4rem .7rem; border-bottom: 1px solid var(--line); vertical-align: top; }
th { background: var(--soft); }
.number { text-align: right; font-variant-numeric: tabular-nums; }
.message { white-space: pre-wrap; overflow-wrap: anywhere; }
.verdict { font-weight: 600; }
""" + "\n".join(f".{v} {{ color: var(--{v}); }}" for v in VERDICTS)


def totals(results: list[Result]) -> str:
    """Such as "3 passed, 1 failed"."""
    counts = {v: sum(r.verdict == v for r in results) for v in VERDICTS}
    return ", ".join(f"{n} {v.lower()}" for v, n in counts.items() if n) or "nothing was run"


def _row(result: Result, folder: Path) -> str:
    log = ""
    if result.log:
        try:
            target = Path(os.path.relpath(result.log, folder)).as_posix()
        except ValueError:                      # another drive on Windows
            target = Path(result.log).as_uri()
        log = f'<a href="{escape(target)}">log</a>'
    coverage = "" if result.coverage is None else f"{result.coverage:.1f}%"
    return (f"<tr><td>{escape(result.test)}</td>"
            f'<td class="number">{result.seed}</td>'
            f'<td class="verdict {result.verdict}">{result.verdict}</td>'
            f'<td class="number">{coverage}</td>'
            f'<td class="number">{result.errors or ""}</td>'
            f'<td class="message">{escape(result.message)}</td>'
            f'<td class="number">{result.seconds:.1f} s</td><td>{log}</td></tr>')


def to_html(results: list[Result], info: dict, folder: Path) -> str:
    groups = {}
    for result in results:
        groups.setdefault(result.testbench, []).append(result)
    parts = [
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width">',
        f"<title>UVM results: {totals(results)}</title><style>{STYLE}</style></head><body>",
        f"<h1>{totals(results).capitalize()}</h1>",
        f'<p class="info">{escape(info["simulator"])}, started {escape(info["started"])}, '
        f'took {info["seconds"]:.0f} s</p>']
    for name, group in groups.items():
        parts += [
            f"<h2>{escape(name)}</h2>",
            '<div class="scroll"><table><tr><th>Test</th><th class="number">Seed</th>'
            '<th>Result</th><th class="number">Coverage</th><th class="number">Errors</th>'
            '<th>First problem</th><th class="number">Time</th><th></th></tr>',
            *[_row(r, folder) for r in group], "</table></div>"]
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def write(results: list[Result], info: dict, folder: Path) -> Path:
    """Write report.html and results.json, and return the page."""
    folder.mkdir(parents=True, exist_ok=True)
    data = {**info, "results": [asdict(r) for r in results]}
    (folder / "results.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    page = folder / "report.html"
    page.write_text(to_html(results, info, folder), encoding="utf-8")
    return page
