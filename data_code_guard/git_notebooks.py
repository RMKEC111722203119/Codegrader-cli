"""Check and safely fix Fabric notebooks that are stored in Git (``notebook-content.py``).

The cell formatting logic is the same as the Fabric run: ``FabricRunner.process_notebook``
(Black, SQLFluff, isort, validators) is reused unchanged. Only the read/write layer differs:
instead of the Fabric APIs, this module parses and rewrites the Git-format notebook file.

Nothing in this module needs ``sempy`` or ``notebookutils``.
"""
from __future__ import annotations

import ast
import difflib
import json
import os
import re
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .validators import CREDENTIAL_PATTERN, SELECT_STAR_PATTERN, validate_cell

MARKER = re.compile(r"^# (METADATA|CELL|MARKDOWN) \*+$")
NOTEBOOK_HEADER = "# Fabric notebook source"
SQL_NOTEBOOK_HEADER = "-- Fabric notebook source"
MAGIC_PREFIX = "# MAGIC"
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build"}

_RUNNER = None


def _runner():
    """One FabricRunner per process (building it is cheap, but SQLFluff startup is not)."""
    global _RUNNER
    if _RUNNER is None:
        from .fabric_runner import FabricRunner

        _RUNNER = FabricRunner()
    return _RUNNER


# ---------------------------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------------------------

def first_line(path: Path) -> str:
    try:
        with open(path, "rb") as handle:
            head = handle.read(200)
    except OSError:
        return ""
    return head.decode("utf-8-sig", errors="replace").splitlines()[0].strip() if head else ""


def is_python_notebook(path: Path) -> bool:
    return path.suffix == ".py" and first_line(path).startswith(NOTEBOOK_HEADER)


def is_sql_notebook(path: Path) -> bool:
    return path.suffix == ".sql" and first_line(path).startswith(SQL_NOTEBOOK_HEADER)


def discover(root: Path) -> tuple[list[Path], list[Path]]:
    """Return (python notebooks, sql notebooks) under ``root``. A single file is accepted too."""
    root = Path(root)
    if root.is_file():
        return ([root] if is_python_notebook(root) else []), ([root] if is_sql_notebook(root) else [])
    python, sql = [], []
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            p = Path(current) / name
            if is_python_notebook(p):
                python.append(p)
            elif is_sql_notebook(p):
                sql.append(p)
    return python, sql


# ---------------------------------------------------------------------------------------------
# Parsing the Git notebook format
# ---------------------------------------------------------------------------------------------

def parse(text: str):
    """Split a notebook file into blocks. Each block records the file line its body starts on."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    blocks = []
    cur = {"kind": "HEAD", "header": None, "lines": [], "start": 1}
    for number, line in enumerate(lines, 1):
        m = MARKER.match(line)
        if m:
            blocks.append(cur)
            cur = {"kind": m.group(1), "header": line, "lines": [], "start": number + 1}
        else:
            cur["lines"].append(line)
    blocks.append(cur)
    return blocks, nl


def _parse_meta(block) -> dict:
    body = [
        l[len("# META "):] if l.startswith("# META ") else l[len("# META"):]
        for l in block["lines"]
        if l.startswith("# META")
    ]
    try:
        return json.loads("\n".join(body))
    except Exception:
        return {}


def split_core(lines):
    """Split a cell body into (leading blanks, code lines, trailing blanks)."""
    a = 0
    while a < len(lines) and lines[a].strip() == "":
        a += 1
    b = len(lines)
    while b > a and lines[b - 1].strip() == "":
        b -= 1
    return lines[:a], lines[a:b], lines[b:]


def to_source(core):
    """Return (source text, is_magic). Cells whose lines all start with '# MAGIC' are un-prefixed."""
    nonblank = [l for l in core if l.strip()]
    magic = bool(nonblank) and all(l.startswith(MAGIC_PREFIX) for l in nonblank)
    if not magic:
        return "\n".join(core), False
    out = []
    for l in core:
        if l.startswith(MAGIC_PREFIX + " "):
            out.append(l[len(MAGIC_PREFIX) + 1:])
        elif l.startswith(MAGIC_PREFIX):
            out.append(l[len(MAGIC_PREFIX):])
        else:
            out.append(l)
    return "\n".join(out), True


def from_source(src: str, magic: bool):
    lines = src.split("\n")
    if not magic:
        return lines
    return [(MAGIC_PREFIX + " " + l) if l.strip() else MAGIC_PREFIX for l in lines]


def read_text(path: Path):
    raw = Path(path).read_bytes().decode("utf-8")
    bom = raw.startswith("﻿")
    return (raw[1:] if bom else raw), bom


# ---------------------------------------------------------------------------------------------
# Safety check on a proposed change
# ---------------------------------------------------------------------------------------------

def _imports_sorted(tree: ast.Module):
    """AST dumps with each run of consecutive imports sorted (isort only reorders within a run)."""
    out, run = [], []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            run.append(ast.dump(node))
            continue
        out.extend(sorted(run))
        run = []
        out.append(ast.dump(node))
    out.extend(sorted(run))
    return out


def _single_quoted_literals(text: str):
    return re.findall(r"'(?:[^'\\]|\\.)*'", text)


def verify_change(old: str, new: str, magic: bool):
    """Is ``new`` just a re-formatting of ``old``? Returns (ok, reason).

    Python cells: the syntax trees must match (imports may be re-ordered within a run).
    SQL and SQL-in-Python cells: only whitespace and letter case may differ, and quoted literals
    must be identical. Anything else is held back for a person to review.
    """
    # Black strips a trailing ';' (for example `spark.sql(query);`). Some projects require it, so a
    # change that removes one is never applied automatically.
    ends_with_semicolon = lambda t: sum(1 for l in t.splitlines() if l.rstrip().endswith(";"))  # noqa: E731
    if ends_with_semicolon(new) < ends_with_semicolon(old):
        return False, "formatting would remove a trailing semicolon"
    has_magic_line = any(l.lstrip().startswith(("%", "!")) for l in old.splitlines())
    if not magic and not has_magic_line:
        try:
            old_tree, new_tree = ast.parse(old), ast.parse(new)
        except SyntaxError as error:
            return False, f"cell does not parse after formatting ({error.msg})"
        if _imports_sorted(old_tree) == _imports_sorted(new_tree):
            return True, "same syntax tree"
    squash = lambda t: re.sub(r"\s+", "", t).lower()  # noqa: E731
    if squash(old) == squash(new) and _single_quoted_literals(old) == _single_quoted_literals(new):
        return True, "whitespace/case only"
    return False, "formatting changes more than whitespace and keyword case"


# ---------------------------------------------------------------------------------------------
# Analysis of one notebook
# ---------------------------------------------------------------------------------------------

def _flag_line(rule_id: str, src: str) -> int:
    """1-based line inside the cell where the flag applies."""
    pattern = {"SEC001": CREDENTIAL_PATTERN, "SQL001": SELECT_STAR_PATTERN}.get(rule_id)
    if pattern is None:
        return 1
    for number, line in enumerate(src.splitlines(), 1):
        if pattern.search(line):
            return number
    return 1


def analyse_notebook(path, line_length: int = 100, use_isort: bool = True, max_cell_lines: int = 150) -> dict:
    """Run the formatter on every code cell without writing anything.

    Returns {path, ok, error, cells:[...]}. Each cell dict has: number (1-based code cell),
    block (index in the file), line (file line of the first code line), language, status, changed,
    safe, safe_reason, old, new, magic, flags.
    """
    path = Path(path)
    try:
        text, _ = read_text(path)
        blocks, _nl = parse(text)
        notebook_meta = {}
        for block in blocks:
            if block["kind"] == "METADATA":
                notebook_meta = _parse_meta(block)
                break

        cells, refs = [], []
        for i, block in enumerate(blocks):
            if block["kind"] != "CELL":
                continue
            lead, core, _trail = split_core(block["lines"])
            src, magic = to_source(core)
            meta = _parse_meta(blocks[i + 1]) if i + 1 < len(blocks) and blocks[i + 1]["kind"] == "METADATA" else {}
            cells.append({"cell_type": "code", "source": [src], "metadata": meta})
            refs.append({"block": i, "line": block["start"] + len(lead), "magic": magic, "old": src})

        runner = _runner()
        _changed, rows, default_language = runner.process_notebook(
            notebook_definition={"metadata": notebook_meta, "cells": cells},
            line_length=line_length,
            use_isort=use_isort,
            max_cell_lines=max_cell_lines,
        )
        row_by_index = {}
        for row in rows:
            m = re.match(r"cell (\d+)$", row["cell"])
            if m:
                row_by_index[int(m.group(1))] = row

        result_cells = []
        for index, (ref, cell) in enumerate(zip(refs, cells)):
            old = ref["old"]
            if not old.strip():
                continue
            new = "".join(cell["source"])
            row = row_by_index.get(index, {})
            flags = [
                {**flag, "line": ref["line"] + _flag_line(flag["rule_id"], old) - 1}
                for flag in validate_cell(old, max_cell_lines)
            ]
            changed = new != old
            safe, reason = (None, "")
            if changed:
                safe, reason = verify_change(old, new, ref["magic"])
            result_cells.append(
                {
                    "number": index + 1,
                    "block": ref["block"],
                    "line": ref["line"],
                    "language": row.get("language", "-"),
                    "status": row.get("status", "unchanged"),
                    "changed": changed,
                    "safe": safe,
                    "safe_reason": reason,
                    "old": old,
                    "new": new,
                    "magic": ref["magic"],
                    "flags": flags,
                }
            )
        return {"path": str(path), "ok": True, "error": "", "default_language": default_language, "cells": result_cells}
    except Exception as error:  # noqa: BLE001 - one bad notebook must not stop a scan
        return {"path": str(path), "ok": False, "error": f"{type(error).__name__}: {error}", "cells": []}


def _analyse_args(args):
    return analyse_notebook(*args)


def analyse_many(paths, line_length=100, use_isort=True, max_cell_lines=150, workers=4):
    paths = [Path(p) for p in paths]
    jobs = [(p, line_length, use_isort, max_cell_lines) for p in paths]
    if workers <= 1 or len(jobs) <= 1:
        return [_analyse_args(j) for j in jobs]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_analyse_args, jobs))


# ---------------------------------------------------------------------------------------------
# Reporting helpers
# ---------------------------------------------------------------------------------------------

def cell_diff(cell: dict, name: str = "cell") -> str:
    return "".join(
        difflib.unified_diff(
            cell["old"].splitlines(keepends=True),
            cell["new"].splitlines(keepends=True),
            fromfile=f"{name} (current)",
            tofile=f"{name} (formatted)",
        )
    )


def first_change(cell: dict):
    """(1-based line in the cell of the first differing line, number of change hunks)."""
    old, new = cell["old"].splitlines(), cell["new"].splitlines()
    ops = [op for op in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes() if op[0] != "equal"]
    first = ops[0][1] + 1 if ops else 1
    return first, len(ops)


def mask_secret(line: str) -> str:
    """Hide the value of a credential-looking assignment so reports never repeat it."""
    return re.sub(r"(=\s*).*$", r"\1***", line) if CREDENTIAL_PATTERN.search(line) else line


# ---------------------------------------------------------------------------------------------
# Applying changes
# ---------------------------------------------------------------------------------------------

def apply_changes(path, cells: list[dict]) -> dict:
    """Write the given (safe) cell changes into the notebook file.

    A cell is only replaced if the file still holds exactly the text that was analysed, so a
    notebook edited since the preview is never overwritten with stale output.
    """
    path = Path(path)
    text, bom = read_text(path)
    blocks, nl = parse(text)
    applied, stale = 0, []
    for cell in cells:
        block = blocks[cell["block"]] if cell["block"] < len(blocks) else None
        if block is None or block["kind"] != "CELL":
            stale.append(cell["number"])
            continue
        lead, core, trail = split_core(block["lines"])
        current, magic = to_source(core)
        if current != cell["old"]:
            stale.append(cell["number"])
            continue
        block["lines"] = lead + from_source(cell["new"], magic) + trail
        applied += 1
    out = []
    for block in blocks:
        if block["header"] is not None:
            out.append(block["header"])
        out.extend(block["lines"])
    new_text = nl.join(out)
    if applied:
        Path(path).write_bytes((("﻿" if bom else "") + new_text).encode("utf-8"))
    return {"applied": applied, "stale": stale}
