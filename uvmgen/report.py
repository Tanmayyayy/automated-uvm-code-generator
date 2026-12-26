"""Writes the results of a run, or the scores of testbenches, as a web page and as JSON."""

from __future__ import annotations

import json
import os
import re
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
.score { font-size: 1.1rem; }
code { font: .9em ui-monospace, monospace; overflow-wrap: anywhere; }
.key { white-space: nowrap; }
.note { opacity: .75; max-width: 60rem; }
""" + "\n".join(f".{v} {{ color: var(--{v}); }}" for v in VERDICTS)


def totals(results: list[Result]) -> str:
    """Such as "3 passed, 1 failed"."""
    counts = {v: sum(r.verdict == v for r in results) for v in VERDICTS}
    return ", ".join(f"{n} {v.lower()}" for v, n in counts.items() if n) or "nothing was run"


def _log_link(log: str, folder: Path) -> str:
    if not log:
        return ""
    try:
        target = Path(os.path.relpath(log, folder)).as_posix()
    except ValueError:                          # another drive on Windows
        target = Path(log).as_uri()
    return f'<a href="{escape(target)}">log</a>'


def _row(result: Result, folder: Path) -> str:
    log = _log_link(result.log, folder)
    coverage = "" if result.coverage is None else f"{result.coverage:.1f}%"
    return (f"<tr><td>{escape(result.test)}</td>"
            f'<td class="number">{result.seed}</td>'
            f'<td class="verdict {result.verdict}">{result.verdict}</td>'
            f'<td class="number">{coverage}</td>'
            f'<td class="number">{result.errors or ""}</td>'
            f'<td class="message">{escape(result.message)}</td>'
            f'<td class="number">{result.seconds:.1f} s</td><td>{log}</td></tr>')


def _page_start(title: str, heading: str, info: dict) -> list[str]:
    return [
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width">',
        f"<title>{escape(title)}</title><style>{STYLE}</style></head><body>",
        f"<h1>{escape(heading)}</h1>",
        f'<p class="info">{escape(info["simulator"])}, started {escape(info["started"])}, '
        f'took {info["seconds"]:.0f} s</p>']


def to_html(results: list[Result], info: dict, folder: Path) -> str:
    groups = {}
    for result in results:
        groups.setdefault(result.testbench, []).append(result)
    parts = _page_start(f"UVM results: {totals(results)}", totals(results).capitalize(), info)
    for name, group in groups.items():
        parts += [
            f"<h2>{escape(name)}</h2>",
            '<div class="scroll"><table><tr><th>Test</th><th class="number">Seed</th>'
            '<th>Result</th><th class="number">Coverage</th><th class="number">Errors</th>'
            '<th>First problem</th><th class="number">Time</th><th></th></tr>',
            *[_row(r, folder) for r in group], "</table></div>"]
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def _write(folder: Path, page: str, html: str, json_name: str, data: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / json_name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (folder / page).write_text(html, encoding="utf-8")
    return folder / page


def write(results: list[Result], info: dict, folder: Path) -> Path:
    """Write report.html and results.json, and return the page."""
    return _write(folder, "report.html", to_html(results, info, folder), "results.json",
                  {**info, "results": [asdict(r) for r in results]})


# ------------------------------------------------------------ bug injection

SECTIONS = (
    ("missed", "Missed",
     "No test noticed these. Look at each one: either a test or a check is missing, or the "
     "change makes no difference that can be seen from outside. No test can catch the second "
     "kind. List those in the config's .no_effect.yaml file with the reason, and they no "
     "longer count."),
    ("unclear", "Unclear",
     "The simulation broke, or a test gave no pass or fail. These count as not caught."),
    ("no effect", "Marked as having no effect",
     "A person decided that these make no visible difference, for the reason given. They were "
     "run anyway, no test caught them, and they are not part of the score."),
    ("caught", "Caught", ""),
)


def score_line(score) -> str:
    """Such as "alu: caught 38 of 40 bugs (95%)", with everything that is left out."""
    if score.problem:
        return f"{score.design}: no score, {score.problem}"
    line = f"{score.design}: caught {score.count('caught')} of {score.total} bugs ({score.percent}%)"
    extra = []
    if score.count("missed"):
        extra.append(f"{score.count('missed')} missed")
    if score.count("unclear"):
        extra.append(f"{score.count('unclear')} unclear")
    if score.count("no effect"):
        extra.append(f"{score.count('no effect')} more marked as having no effect")
    if len(score.outcomes) < score.injected:
        extra.append(f"only {len(score.outcomes)} of {score.injected} injected bugs were run")
    return ", ".join([line, *extra])


def _score_row(o, score, folder: Path) -> str:
    if o.caught_by:
        # m_smoke_test is shown as smoke, the short name that --test also takes.
        names = [re.sub(rf"^{score.design}_(\w+)_test$", r"\1", t) for t in o.caught_by]
        every = score.every_test and len(names) == len(score.tests) > 1
        detail = f"{'all tests' if every else ', '.join(names)}\n{o.message}"
        if o.no_effect:
            detail += f"\nMarked as having no effect ({o.no_effect}), which is wrong"
    else:
        detail = o.message or o.no_effect
    return (f'<tr><td class="key"><code>{o.key}</code></td><td>{escape(o.file)}:{o.line}</td>'
            f"<td><code>{escape(o.code)}</code></td>"
            f"<td><code>{escape(o.before)}</code></td><td><code>{escape(o.after)}</code></td>"
            f'<td class="message">{escape(detail)}</td><td>{_log_link(o.log, folder)}</td></tr>')


def scores_to_html(scores: list, info: dict, folder: Path) -> str:
    parts = _page_start("Bug injection", "How many injected bugs do the tests catch?", info)
    for score in scores:
        parts += [f"<h2>{escape(score.design)}</h2>",
                  f'<p class="score message">{escape(score_line(score))}</p>']
        if score.problem:
            continue
        seeds = f"{score.seeds[0]}" if len(score.seeds) == 1 else \
            f"{score.seeds[0]} to {score.seeds[-1]}"
        parts.append(f'<p class="note">Tests: {escape(", ".join(score.tests))}. Seed {seeds}.</p>')
        if score.every_test:
            parts.append("<table><tr><th>Test</th><th class=\"number\">Bugs caught</th>"
                         "<th class=\"number\">Caught by no other test</th></tr>")
            for test in score.tests:
                caught = [o for o in score.outcomes if test in o.caught_by]
                alone = sum(len(o.caught_by) == 1 for o in caught)
                parts.append(f'<tr><td>{escape(test)}</td><td class="number">{len(caught)}</td>'
                             f'<td class="number">{alone}</td></tr>')
            parts.append("</table>")
        for status, title, note in SECTIONS:
            group = [o for o in score.outcomes if o.status == status]
            if not group:
                continue
            detail = {"caught": "Caught by, and first problem",
                      "missed": ""}.get(status, "Reason")
            parts += [f"<h3>{title}: {len(group)}</h3>"]
            if note:
                parts.append(f'<p class="note">{escape(note)}</p>')
            parts += ['<div class="scroll"><table><tr><th>Bug</th><th>Place</th><th>Line</th>'
                      f"<th>Original</th><th>Changed to</th><th>{detail}</th><th></th></tr>",
                      *[_score_row(o, score, folder) for o in group], "</table></div>"]
    parts.append("</body></html>")
    return "\n".join(parts) + "\n"


def write_scores(scores: list, info: dict, folder: Path) -> Path:
    """Write score.html and score.json, and return the page."""
    data = {**info, "designs": [{**asdict(s), "caught": s.count("caught"), "total": s.total,
                                 "percent": s.percent} for s in scores]}
    return _write(folder, "score.html", scores_to_html(scores, info, folder), "score.json", data)
