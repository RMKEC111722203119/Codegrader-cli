"""Command line for running Data Code Guard on Fabric notebooks stored in Git.

    data-code-guard check PATH [--report-dir DIR]
    data-code-guard fix   PATH [--apply] [--yes] [--backup-dir DIR] [--report-dir DIR]

``check`` never changes a file.
``fix`` shows a preview first and changes nothing unless the change is confirmed: either answer
``y`` at the prompt (interactive terminal) or pass ``--apply`` (scripts, Claude, CI).

Exit codes: 0 nothing to do or changes applied, 1 formatting changes pending / found, 2 error.
"""
from __future__ import annotations

import argparse
import csv
import shutil
import sys
from pathlib import Path

from . import git_notebooks as gn


def _git_root(path: Path):
    for parent in [path.resolve(), *path.resolve().parents]:
        if (parent / ".git").exists():
            return parent
    return None


def _display(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return Path(path).as_posix()


def _analyse(args):
    root = Path(args.path)
    if not root.exists():
        print(f"Path not found: {root}", file=sys.stderr)
        raise SystemExit(2)
    python, sql = gn.discover(root)
    base = root if root.is_dir() else root.parent
    results = gn.analyse_many(
        python,
        line_length=args.line_length,
        use_isort=not args.no_isort,
        max_cell_lines=args.max_cell_lines,
        workers=args.workers,
    )
    return base, results, sql


def _write_report(report_dir: Path, name: str, base: Path, results: list[dict]) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    target = report_dir / name
    with target.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["notebook", "cell", "line", "language", "status", "safe_to_apply", "held_back_reason", "flags"])
        for r in results:
            rel = _display(r["path"], base)
            if not r["ok"]:
                writer.writerow([rel, "-", "", "-", "FAILED: " + r["error"], "", "", ""])
                continue
            for c in r["cells"]:
                writer.writerow(
                    [
                        rel, c["number"], c["line"], c["language"], c["status"],
                        "" if c["safe"] is None else ("yes" if c["safe"] else "no"),
                        "" if c["safe"] in (None, True) else c["safe_reason"],
                        "; ".join(f["rule_id"] for f in c["flags"]),
                    ]
                )
    return target


def _summarise(results: list[dict]):
    cells = [(r, c) for r in results if r["ok"] for c in r["cells"]]
    changed = [(r, c) for r, c in cells if c["changed"]]
    safe = [(r, c) for r, c in changed if c["safe"]]
    held = [(r, c) for r, c in changed if not c["safe"]]
    skipped = [(r, c) for r, c in cells if c["status"].startswith("skipped")]
    failed = [r for r in results if not r["ok"]]
    return cells, changed, safe, held, skipped, failed


def _print_summary(base: Path, results: list[dict], sql: list[Path], verb: str):
    cells, changed, safe, held, skipped, failed = _summarise(results)
    notebooks = {r["path"] for r, _ in changed}
    print(f"Notebooks scanned : {len(results)}   code cells: {len(cells)}")
    print(f"Cells to {verb:<9}: {len(changed)} in {len(notebooks)} notebook(s)")
    print(f"  safe to apply   : {len(safe)}")
    print(f"  held back       : {len(held)}  (formatting would change more than whitespace/case; review by hand)")
    print(f"Cells skipped     : {len(skipped)}  (could not be parsed or unsupported language)")
    if sql:
        print(f"SQL notebooks not processed: {len(sql)}")
    if failed:
        print(f"Notebooks that failed to read: {len(failed)}")
    for r, c in changed:
        mark = "safe" if c["safe"] else "HELD BACK: " + c["safe_reason"]
        print(f"  {_display(r['path'], base)}  cell {c['number']} (line {c['line']}, {c['language']})  [{mark}]")
    for r, c in skipped:
        print(f"  skipped: {_display(r['path'], base)}  cell {c['number']}: {c['status']}")
    flagged = {}
    for _r, c in cells:
        for f in c["flags"]:
            flagged[f["rule_id"]] = flagged.get(f["rule_id"], 0) + 1
    if flagged:
        print("Warnings (informational): " + ", ".join(f"{k} x{v}" for k, v in sorted(flagged.items())))
    return changed, safe, held


def cmd_check(args) -> int:
    base, results, sql = _analyse(args)
    changed, _safe, _held = _print_summary(base, results, sql, "format")
    report = _write_report(Path(args.report_dir), "data-code-guard-check.csv", base, results)
    print(f"Report: {report}")
    failed = [r for r in results if not r["ok"]]
    if failed:
        return 2
    return 1 if changed else 0


def _backup(base: Path, files: list[Path], backup_dir: Path):
    for f in files:
        target = backup_dir / _display(str(f), base)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)


def cmd_fix(args) -> int:
    base, results, sql = _analyse(args)
    changed, safe, held = _print_summary(base, results, sql, "fix")
    report_dir = Path(args.report_dir)
    report = _write_report(report_dir, "data-code-guard-fix-preview.csv", base, results)
    diff_dir = report_dir / "diffs"
    diff_dir.mkdir(parents=True, exist_ok=True)
    for r, c in changed:
        name = _display(r["path"], base).replace("/", "__") + f"__cell{c['number']}.diff"
        (diff_dir / name).write_text(gn.cell_diff(c, _display(r["path"], base)), encoding="utf-8")
    print(f"Preview report: {report}\nDiffs: {diff_dir}")
    if any(not r["ok"] for r in results):
        print("Some notebooks could not be read; fix aborted.", file=sys.stderr)
        return 2
    if not safe:
        print("Nothing to apply.")
        return 1 if held else 0

    # ---- ask before changing anything ----------------------------------------------------
    notebooks = sorted({r["path"] for r, _ in safe})
    if not args.apply:
        if args.yes or not sys.stdin.isatty():
            print("\nPREVIEW ONLY - no files were changed. Re-run with --apply to write these changes.")
            return 1
        try:
            answer = input(f"\nApply {len(safe)} cell change(s) to {len(notebooks)} notebook(s)? [y/N] ").strip().lower()
        except EOFError:  # no one to answer: treat as "no"
            print("\nPREVIEW ONLY - no files were changed. Re-run with --apply to write these changes.")
            return 1
        if answer not in {"y", "yes"}:
            print("Cancelled. No files were changed.")
            return 1

    # ---- a way back: Git, or an explicit backup folder ------------------------------------
    if args.backup_dir:
        _backup(base, [Path(p) for p in notebooks], Path(args.backup_dir))
        print(f"Backed up originals to {args.backup_dir}")
    elif _git_root(base) is None:
        print("This folder is not a Git repository. Pass --backup-dir <folder> so the originals can be restored.", file=sys.stderr)
        return 2
    else:
        print("Git is the backup: review with 'git diff' and undo with 'git checkout -- <file>'.")

    by_path = {}
    for r, c in safe:
        by_path.setdefault(r["path"], []).append(c)
    applied = 0
    for path, cells in by_path.items():
        outcome = gn.apply_changes(path, cells)
        applied += outcome["applied"]
        if outcome["stale"]:
            print(f"  not applied (file changed since preview): {_display(path, base)} cells {outcome['stale']}")

    # ---- verify: re-check what was written -------------------------------------------------
    again = gn.analyse_many(
        notebooks, line_length=args.line_length, use_isort=not args.no_isort,
        max_cell_lines=args.max_cell_lines, workers=args.workers,
    )
    left = [(r, c) for r in again if r["ok"] for c in r["cells"] if c["changed"] and c["safe"]]
    print(f"\nApplied {applied} cell change(s) in {len(notebooks)} notebook(s).")
    print(f"Re-check: {len(left)} formatting change(s) still pending in those notebooks (expected 0).")
    if held:
        print(f"{len(held)} cell(s) were held back and still need review by hand.")
    return 0 if not left else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="data-code-guard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("path", help="project folder (or a single notebook-content.py)")
        p.add_argument("--report-dir", default="data-code-guard-report", help="where reports and diffs are written (keep outside the project)")
        p.add_argument("--line-length", type=int, default=100)
        p.add_argument("--no-isort", action="store_true")
        p.add_argument("--max-cell-lines", type=int, default=150)
        p.add_argument("--workers", type=int, default=4)

    check = sub.add_parser("check", help="report cells that are not formatted to standard; changes nothing")
    common(check)
    check.set_defaults(func=cmd_check)

    fix = sub.add_parser("fix", help="preview formatting changes, then apply them once confirmed")
    common(fix)
    fix.add_argument("--apply", action="store_true", help="confirmed: write the safe changes")
    fix.add_argument("--yes", action="store_true", help="never prompt; without --apply this just previews")
    fix.add_argument("--backup-dir", help="copy originals here before writing (required outside a Git repository)")
    fix.set_defaults(func=cmd_fix)
    return parser


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
