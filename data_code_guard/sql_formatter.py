import json
import subprocess
import sys
import tempfile
from pathlib import Path

from .resources import get_sqlfluff_config_path


import re

_PLACEHOLDER_PATTERN = re.compile(
    r"\{\{.*?\}\}|\$?\{[^{}\n]*\}",
    re.DOTALL,
)

_MASK_PATTERN = re.compile(
    r"codeguard_ph_(\d+)_",
    re.IGNORECASE,
)


def _mask_placeholders(source: str) -> tuple[str, dict[int, str]]:
    """
    Replace {var}, ${var} and {{var}} with valid SQL identifiers
    so SQLFluff can parse the cell.
    """
    mapping: dict[int, str] = {}

    def replace(match):
        index = len(mapping)
        mapping[index] = match.group(0)
        return f"codeguard_ph_{index}_"

    return _PLACEHOLDER_PATTERN.sub(replace, source), mapping


def _unmask_placeholders(source: str, mapping: dict[int, str]) -> str:
    """
    Restore the original placeholders.
    Raises if any placeholder was lost, so the cell is left unchanged.
    """
    found = set()

    def restore(match):
        index = int(match.group(1))
        found.add(index)
        return mapping[index]

    restored = _MASK_PATTERN.sub(restore, source)

    if found != set(mapping):
        raise RuntimeError(
            "A placeholder could not be restored after formatting. "
            "The original SQL was preserved."
        )

    return restored


SUPPORTED_DIALECTS = {
    "sparksql",
    "tsql",
    "databricks",
    "snowflake",
}

TIMEOUT_SECONDS = 120


def _run_sqlfluff(args: list[str]) -> subprocess.CompletedProcess:
    """
    Run SQLFluff using the current Python interpreter.

    Using `python -m sqlfluff` avoids depending on a
    `sqlfluff` executable being available on PATH.
    """
    command = [sys.executable, "-m", "sqlfluff", *args]

    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_SECONDS,
        )

    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f"SQLFluff timed out after {TIMEOUT_SECONDS} seconds."
        ) from error

    except FileNotFoundError as error:
        raise RuntimeError(
            "Python interpreter could not be started to run SQLFluff."
        ) from error


def _parse_errors(lint_stdout: str) -> list[str]:
    """
    Return parse-error descriptions from SQLFluff JSON output.

    SQLFluff reports unparsable SQL as violations whose
    code starts with 'PRS'.
    """
    try:
        results = json.loads(lint_stdout)
    except (json.JSONDecodeError, TypeError):
        return []

    errors = []

    for file_result in results:
        for violation in file_result.get("violations", []):
            code = str(violation.get("code", ""))

            if code.startswith("PRS"):
                errors.append(
                    violation.get("description", "Parse error")
                )

    return errors


def format_sql(
    source: str,
    dialect: str,
) -> tuple[str, bool]:
    """
    Safely format SQL using SQLFluff.

    Returns
    -------
    tuple[str, bool]
        formatted SQL, changed flag

    Raises
    ------
    TypeError
        When source or dialect is not a string.
    ValueError
        When the dialect is unsupported.
    RuntimeError
        When SQLFluff cannot safely format the SQL.
        The caller should leave the original cell unchanged.
    """

    # ---------------------------------------------------------
    # Input validation
    # ---------------------------------------------------------

    if not isinstance(source, str):
        raise TypeError("source must be a string.")

    if not isinstance(dialect, str):
        raise TypeError("dialect must be a string.")

    dialect = dialect.strip().lower()

    if dialect not in SUPPORTED_DIALECTS:
        raise ValueError(
            f"Unsupported SQL dialect: {dialect}. "
            f"Supported dialects: {sorted(SUPPORTED_DIALECTS)}"
        )

    # Empty / whitespace-only SQL
    if not source.strip():
        return source, False

    original = source
    masked_source, placeholder_map = _mask_placeholders(original)
    config_path = get_sqlfluff_config_path()

    if not config_path:
        raise RuntimeError(
            "SQLFluff configuration path could not be resolved."
        )

    common_args = [
        "--dialect",
        dialect,
        "--config",
        config_path,
        "--templater",
        "raw",
    ]

    # ---------------------------------------------------------
    # Work only on a temporary copy
    # ---------------------------------------------------------

    with tempfile.TemporaryDirectory() as temp_dir:

        sql_file = Path(temp_dir) / "cell.sql"

        # sql_file.write_text(original, encoding="utf-8")
        sql_file.write_text(masked_source, encoding="utf-8")
        # -----------------------------------------------------
        # 1. Lint first: confirm the SQL can be parsed
        # -----------------------------------------------------

        lint_result = _run_sqlfluff(
            [
                "lint",
                str(sql_file),
                *common_args,
                "--format",
                "json",
            ]
        )

        # 0 = clean, 1 = violations found.
        # Anything else is a usage/config/runtime failure.
        if lint_result.returncode not in {0, 1}:
            message = (
                lint_result.stderr.strip()
                or lint_result.stdout.strip()
                or "Unknown SQLFluff lint error."
            )

            raise RuntimeError(
                f"SQLFluff lint failed for {dialect} SQL: {message}"
            )

        # Exit code 1 also covers unparsable SQL,
        # so inspect the JSON for parse errors.
        parse_errors = _parse_errors(lint_result.stdout)

        if parse_errors:
            raise RuntimeError(
                f"SQLFluff could not parse this {dialect} SQL: "
                f"{parse_errors[0]}"
            )

        # -----------------------------------------------------
        # 2. Apply fixes to the temporary copy
        # -----------------------------------------------------

        fix_result = _run_sqlfluff(
            [
                "fix",
                str(sql_file),
                *common_args,
                "--force",
            ]
        )

        if fix_result.returncode not in {0, 1}:
            message = (
                fix_result.stderr.strip()
                or fix_result.stdout.strip()
                or "Unknown SQLFluff formatting error."
            )

            raise RuntimeError(
                f"SQLFluff formatting failed: {message}"
            )

        # formatted = sql_file.read_text(encoding="utf-8")
        formatted = _unmask_placeholders(
            sql_file.read_text(encoding="utf-8"),
            placeholder_map,
        )
    # ---------------------------------------------------------
    # Safety checks
    # ---------------------------------------------------------

    if not formatted.strip():
        raise RuntimeError(
            "SQLFluff returned empty SQL. "
            "The original SQL was preserved."
        )

    # Preserve the original trailing-newline behaviour
    if original.endswith("\n") and not formatted.endswith("\n"):
        formatted += "\n"

    if not original.endswith("\n") and formatted.endswith("\n"):
        formatted = formatted.rstrip("\n")

    return formatted, formatted != original