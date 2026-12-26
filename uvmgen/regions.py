"""Keeps hand-written code when a file is generated again.

A generated file has regions for hand-written code:

    // uvmgen user begin: model state
    ...
    // uvmgen user end

Everything outside them belongs to the generator. A manifest next to the files
stores a hash of what was generated, so that an edit can be told apart from an
older version of the template.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

MANIFEST = ".uvmgen.json"
BEGIN = re.compile(r"\s*// uvmgen user begin: (.+?)\s*")
END = re.compile(r"\s*// uvmgen user end\s*")


class RegionError(Exception):
    """Writing the files would lose hand-written code."""


@dataclass
class Report:
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)      # "file: region"
    leftover: list[str] = field(default_factory=list)  # no longer generated


def split(text: str) -> tuple[str, dict[str, str]]:
    """Separate a file into the text outside its regions, and each region."""
    outside, regions = [], {}
    name = None
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        begin, end = BEGIN.fullmatch(line), END.fullmatch(line)
        if (begin and name) or (end and not name):
            raise RegionError(f"line {number}: 'user begin' and 'user end' do not match up")
        if begin:
            name = begin[1]
            if name in regions:
                raise RegionError(f"line {number}: the region '{name}' is there twice")
            regions[name] = ""
            outside.append(line)
        elif end:
            name = None
            outside.append(line)
        elif name:
            regions[name] += line
        else:
            outside.append(line)
    if name:
        raise RegionError(f"the region '{name}' has no 'user end' line")
    return "".join(outside), regions


def fill(text: str, bodies: dict[str, str]) -> str:
    """Replace the content of the regions in `bodies`."""
    out, name = [], None
    for line in text.splitlines(keepends=True):
        if END.fullmatch(line):
            name = None
        if name not in bodies:
            out.append(line)
        if begin := BEGIN.fullmatch(line):
            name = begin[1]
            out.append(bodies.get(name, ""))
    return "".join(out)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")     # turns CRLF into LF


def _merge(new: str, old: str, record: dict | None) -> tuple[str, list[str], list[str]]:
    """Return the new text with the old edits, the regions kept, and problems."""
    new_outside, new_regions = split(new)
    try:
        old_outside, old_regions = split(old)
    except RegionError as err:
        return new, [], [str(err)]

    record = record or {"outside": None, "regions": {}}
    problems = []
    if old_outside != new_outside and _hash(old_outside) != record["outside"]:
        problems.append("was edited outside the user regions")

    edits = {}
    for name, body in old_regions.items():
        if _hash(body) == record["regions"].get(name) or body == new_regions.get(name):
            continue        # still the generated text
        if name in new_regions:
            edits[name] = body
        elif body.strip():
            problems.append(f"has your code in the region '{name}', "
                            "which is not generated any more")
    return fill(new, edits), list(edits), problems


def write_files(folder: Path, files: dict[str, str], force: bool = False) -> Report:
    """Write generated files, keeping the user regions of existing ones.

    Nothing is written if any file has a problem. With `force`, a file with a
    problem is copied to FILE.bak first and then replaced.
    """
    manifest_path = folder / MANIFEST
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(_read(manifest_path))
        except ValueError as err:
            raise RegionError(f"{manifest_path} is damaged: {err}. If you delete it, "
                              "every difference is treated as your edit") from err

    report = Report()
    results, backups, all_problems = {}, [], []
    for name, new in files.items():
        path = folder / name
        if not path.exists():
            results[name] = new
            continue
        old = _read(path)
        merged, kept, problems = _merge(new, old, manifest.get(name))
        if problems:
            all_problems += [f"{path} {p}" for p in problems]
            backups.append((path, old))
        report.kept += [f"{name}: {region}" for region in kept]
        if merged == old:
            report.unchanged.append(name)
        else:
            results[name] = merged

    if all_problems and not force:
        raise RegionError("nothing was written, because your edits would be lost:\n  "
                          + "\n  ".join(all_problems)
                          + "\nMove the edits into a user region, or use --force to "
                            "replace these files and keep a .bak copy")
    for path, old in backups:
        backup = path.with_name(path.name + ".bak")
        number = 1
        while backup.exists():      # never replace an earlier backup
            number += 1
            backup = path.with_name(f"{path.name}.bak{number}")
        backup.write_text(old, encoding="utf-8", newline="\n")

    for name, text in results.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        ending = "\r\n" if path.suffix == ".bat" else "\n"
        path.write_text(text, encoding="utf-8", newline=ending)
        report.written.append(name)

    report.leftover = sorted(n for n in manifest if n not in files and (folder / n).exists())
    for name, text in files.items():
        outside, regions = split(text)
        manifest[name] = {"outside": _hash(outside),
                          "regions": {n: _hash(b) for n, b in regions.items()}}
    manifest = {n: manifest[n] for n in sorted(manifest) if n in files or n in report.leftover}
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return report
