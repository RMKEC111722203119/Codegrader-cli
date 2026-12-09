#!/usr/bin/env python3
"""T29 - Code Formatting Standard.

Independent test case. This file imports no other check and not the orchestrator. It uses the
``data_code_guard`` package that ships in this same repository and is installed together with the
``checks`` command, so there is nothing extra to install. That package holds the Data Code Guard
formatting logic that is also used inside Microsoft Fabric.

This check only REPORTS. It never modifies a source file. Applying the fixes is done with
``data-code-guard fix <project>``, which previews first and changes nothing until confirmed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

TEST_ID = "T29"
TEST_NAME = "Code Formatting Standard"
TEST_VERSION = "1.0.0"
DEFAULT_SEVERITY = "Low"
DEFAULT_CONFIDENCE = "Certain"
SUPPORTED_EXTENSIONS = [".py"]
CATEGORY = "Code Formatting"

FLAG_DETAILS = {
    "SEC001": {
        "severity": "High", "confidence": "Likely", "category": "Data Security",
        "reason": "Possible hard-coded credential detected.",
        "expected": "Credentials are read from a secret store, never written in a notebook.",
        "suggestion": "Remove the value and read it from Azure Key Vault or an approved secret store.",
        "blocking": True,
    },
    "GEN001": {
        "severity": "Low", "confidence": "Certain", "category": "Code Quality",
        "reason": "Cell is longer than the recommended maximum.",
        "expected": "Cells stay within the configured maximum length.",
        "suggestion": "Split the cell into smaller cells or move logic into functions.",
        "blocking": False,
    },
    "SQL001": {
        "severity": "Low", "confidence": "Certain", "category": "Code Quality",
        "reason": "SELECT * usage detected.",
        "expected": "Columns are listed explicitly.",
        "suggestion": "List the required columns instead of SELECT *.",
        "blocking": False,
    },
}


def metadata() -> dict[str, Any]:
    return {
        "test_id": TEST_ID,
        "test_name": TEST_NAME,
        "test_version": TEST_VERSION,
        "description": "Checks Fabric Git notebooks against the Data Code Guard formatting standard.",
        "default_severity": DEFAULT_SEVERITY,
        "default_confidence": DEFAULT_CONFIDENCE,
        "supported_extensions": SUPPORTED_EXTENSIONS,
        "parameters": {
            "line_length": 100, "use_isort": True, "max_cell_lines": 150,
            "max_workers": 4, "report_flags": [],
        },
    }


def empty_response(status: str, summary: str, **extra: Any) -> dict[str, Any]:
    response = {
        "contract_version": "1.0",
        "test": {"test_id": TEST_ID, "test_name": TEST_NAME, "test_version": TEST_VERSION},
        "status": status, "summary": summary,
        "files_received": 0, "files_scanned": 0, "findings_count": 0,
        "findings": [], "warnings": [], "errors": [],
    }
    response.update(extra)
    return response


def safe_path(project_dir: Path, relative: str) -> Path | None:
    candidate = (project_dir / relative).resolve()
    return candidate if project_dir == candidate or project_dir in candidate.parents else None


def run(request: dict[str, Any]) -> dict[str, Any]:
    try:
        from data_code_guard import git_notebooks as gn
    except ImportError as error:
        return empty_response(
            "ERROR", "data-code-guard is not installed.",
            errors=[{"message": f"Cannot import data_code_guard ({error}). Reinstall Checks with the setup-checks skill so both packages are installed."}],
        )

    configuration = request.get("test_configuration", {}) or {}
    parameters = configuration.get("parameters", {}) or {}
    severity = configuration.get("severity", DEFAULT_SEVERITY)
    confidence = configuration.get("confidence", DEFAULT_CONFIDENCE)
    report_flags = set(parameters.get("report_flags", []))
    project_dir = Path(request["project_dir"]).resolve()
    files = request.get("files", [])

    warnings: list[dict[str, Any]] = []
    notebooks: list[Path] = []
    relative_by_path: dict[str, str] = {}
    for relative in files:
        path = safe_path(project_dir, relative)
        if path is None:
            warnings.append({"file_path": relative, "message": "Path escapes project_dir; ignored."})
            continue
        if not path.is_file():
            continue
        if gn.is_python_notebook(path):
            notebooks.append(path)
            relative_by_path[str(path)] = relative
        elif gn.is_sql_notebook(path):
            warnings.append({"file_path": relative, "message": "SQL notebook (.sql) is not processed by this check."})

    results = gn.analyse_many(
        notebooks,
        line_length=int(parameters.get("line_length", 100)),
        use_isort=bool(parameters.get("use_isort", True)),
        max_cell_lines=int(parameters.get("max_cell_lines", 150)),
        workers=int(parameters.get("max_workers", 4)),
    )

    findings: list[dict[str, Any]] = []
    scanned = 0
    for result in sorted(results, key=lambda r: relative_by_path.get(r["path"], r["path"])):
        relative = relative_by_path.get(str(Path(result["path"])), result["path"])
        if not result["ok"]:
            warnings.append({"file_path": relative, "message": f"Notebook could not be read: {result['error']}"})
            continue
        scanned += 1
        for cell in result["cells"]:
            if cell["status"].startswith("skipped"):
                warnings.append({
                    "file_path": relative, "cell_number": cell["number"],
                    "message": f"Cell not checked - {cell['status']}",
                })
            if cell["changed"]:
                first, hunks = gn.first_change(cell)
                evidence_line = cell["old"].splitlines()[first - 1] if cell["old"].splitlines() else ""
                findings.append({
                    "test_id": TEST_ID, "test_name": TEST_NAME, "test_version": TEST_VERSION,
                    "severity": severity, "confidence": confidence, "category": CATEGORY,
                    "language": cell["language"], "file_path": relative,
                    "line_number": cell["line"] + first - 1, "column_number": 1,
                    "end_line_number": None, "end_column_number": None,
                    "cell_number": cell["number"], "symbol": None, "symbol_type": None,
                    "evidence": gn.mask_secret(evidence_line.strip())[:500],
                    "reason": f"Cell is not formatted to the coding standard ({cell['language']}): {hunks} change hunk(s).",
                    "expected": "Black (Python/PySpark) or SQLFluff (SQL) formatting.",
                    "suggestion": (
                        "Run 'data-code-guard fix <project>' to preview and apply the formatting."
                        if cell["safe"]
                        else "Formatting would change more than whitespace and keyword case; review and format this cell by hand."
                    ),
                    "documentation_reference": "Data Code Guard formatting standard",
                    "blocking_recommendation": False,
                })
            for flag in cell["flags"]:
                if flag["rule_id"] not in report_flags:
                    continue
                detail = FLAG_DETAILS.get(flag["rule_id"], {})
                source_lines = cell["old"].splitlines()
                offset = flag["line"] - cell["line"]
                text = source_lines[offset] if 0 <= offset < len(source_lines) else ""
                findings.append({
                    "test_id": TEST_ID, "test_name": TEST_NAME, "test_version": TEST_VERSION,
                    "severity": detail.get("severity", severity),
                    "confidence": detail.get("confidence", confidence),
                    "category": detail.get("category", CATEGORY),
                    "language": cell["language"], "file_path": relative,
                    "line_number": flag["line"], "column_number": 1,
                    "end_line_number": None, "end_column_number": None,
                    "cell_number": cell["number"], "symbol": flag["rule_id"], "symbol_type": "validator_rule",
                    "evidence": gn.mask_secret(text.strip())[:500],
                    "reason": detail.get("reason", flag["message"]),
                    "expected": detail.get("expected", ""),
                    "suggestion": detail.get("suggestion", ""),
                    "documentation_reference": "Data Code Guard validators",
                    "blocking_recommendation": bool(detail.get("blocking", False)),
                })

    findings.sort(key=lambda f: (f["file_path"], f["cell_number"] or 0, f["line_number"] or 0, f["column_number"] or 0))
    unique, seen = [], set()
    for finding in findings:
        key = (finding["file_path"], finding["line_number"], finding["column_number"], finding["reason"])
        if key not in seen:
            seen.add(key)
            unique.append(finding)

    summary = f"{len(unique)} finding(s) in {scanned} notebook(s)." if unique else f"{scanned} notebook(s) meet the formatting standard."
    return {
        "contract_version": "1.0",
        "test": {"test_id": TEST_ID, "test_name": TEST_NAME, "test_version": TEST_VERSION},
        "status": "FAILED" if unique else "PASSED",
        "summary": summary,
        "files_received": len(files), "files_scanned": scanned,
        "findings_count": len(unique), "findings": unique,
        "warnings": warnings, "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=TEST_NAME)
    parser.add_argument("--describe", action="store_true")
    parser.add_argument("--input")
    parser.add_argument("--output")
    args = parser.parse_args()
    if args.describe:
        print(json.dumps(metadata(), indent=2))
        return 0
    if not args.input or not args.output:
        parser.error("--input and --output are required")
    try:
        request = json.loads(Path(args.input).read_text(encoding="utf-8"))
        response = run(request)
    except Exception as error:  # noqa: BLE001 - the contract requires an ERROR response, not a crash
        response = empty_response("ERROR", f"Unexpected failure: {type(error).__name__}", errors=[{"message": str(error)}])
    Path(args.output).write_text(json.dumps(response, indent=2), encoding="utf-8")
    return 2 if response["status"] == "ERROR" else 0


if __name__ == "__main__":
    raise SystemExit(main())
