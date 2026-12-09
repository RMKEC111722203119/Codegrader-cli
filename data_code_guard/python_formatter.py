import re

import black
import isort

from .embedded_sql import format_embedded_sql


_MAGIC_PLACEHOLDER = re.compile(
    r"^\s*# __CODEGUARD_MAGIC_(\d+)__\s*$"
)

# Simple assignment:
#
# x = value
# customer_id = value
# df_name = function(...)
#
# Deliberately DOES NOT match:
# ==, !=, >=, <=, :=
# +=, -=, *=, /=
# type annotations
# unpacking
# multiline assignment expressions
_SIMPLE_ASSIGNMENT = re.compile(
    r"^(?P<indent>[ \t]*)"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"\s*=\s*"
    r"(?P<value>.+)$"
)


def _parse_simple_assignment(line: str):
    """
    Return assignment components only for safe,
    single-line Python assignments.
    """

    match = _SIMPLE_ASSIGNMENT.match(line)

    if not match:
        return None

    value = match.group("value")

    # Avoid comparisons / walrus / augmented assignment.
    if re.search(
        r"(^|[^=!<>:])(?:==|!=|>=|<=|:=)",
        line,
    ):
        return None

    # Avoid inline comments because alignment should not
    # unexpectedly move comment relationships.
    if " #" in value:
        return None

    return {
        "indent": match.group("indent"),
        "name": match.group("name"),
        "value": value,
    }


def _align_assignment_block(lines, start, end):
    """
    Align '=' inside one consecutive group of assignments.
    """

    parsed = [
        _parse_simple_assignment(lines[index])
        for index in range(start, end)
    ]

    if any(item is None for item in parsed):
        return

    # All assignments must belong to the same indentation level.
    indent = parsed[0]["indent"]

    if any(item["indent"] != indent for item in parsed):
        return

    # One assignment alone does not need alignment.
    if len(parsed) < 2:
        return

    max_name_length = max(
        len(item["name"])
        for item in parsed
    )

    for offset, item in enumerate(parsed):
        padding = " " * (
            max_name_length - len(item["name"])
        )

        lines[start + offset] = (
            f"{item['indent']}"
            f"{item['name']}"
            f"{padding} = "
            f"{item['value']}"
        )


def _align_assignments(source: str) -> str:
    """
    Align consecutive groups of simple assignments.

    Example:

        jrn_id = ...
        jrn_desc = ...
        jrn_tp = ...

    becomes:

        jrn_id   = ...
        jrn_desc = ...
        jrn_tp   = ...

    Other Python statements are untouched.
    """

    lines = source.split("\n")

    index = 0

    while index < len(lines):

        current = _parse_simple_assignment(
            lines[index]
        )

        if current is None:
            index += 1
            continue

        start = index
        indent = current["indent"]

        index += 1

        while index < len(lines):

            next_assignment = (
                _parse_simple_assignment(
                    lines[index]
                )
            )

            if (
                next_assignment is None
                or next_assignment["indent"] != indent
            ):
                break

            index += 1

        end = index

        _align_assignment_block(
            lines,
            start,
            end,
        )

    return "\n".join(lines)


def format_python(
    source: str,
    line_length: int = 100,
    use_isort: bool = False,
    format_sql_strings: bool = True,
    sql_dialect: str = "sparksql",
    align_assignments: bool = True,
) -> tuple[str, bool]:
    """
    Safely format Python/PySpark code.

    Processing order:

        1. Protect Fabric/IPython magic commands
        2. Optional isort
        3. Black
        4. Align consecutive simple assignments
        5. Format embedded SQL strings
        6. Restore magic commands
    """

    if not isinstance(source, str):
        raise TypeError(
            "source must be a string."
        )

    if line_length <= 0:
        raise ValueError(
            "line_length must be greater than 0."
        )

    if not source.strip():
        return source, False

    original = source

    # ---------------------------------------------------------
    # Protect Fabric/IPython magic and shell lines
    # ---------------------------------------------------------

    saved_lines = {}
    protected_lines = []

    for index, line in enumerate(
        source.split("\n")
    ):

        stripped = line.lstrip()

        if stripped.startswith(("%", "!")):

            saved_lines[index] = line

            protected_lines.append(
                f"# __CODEGUARD_MAGIC_{index}__"
            )

        else:
            protected_lines.append(line)

    working_source = "\n".join(
        protected_lines
    )

    # ---------------------------------------------------------
    # Optional import sorting
    # ---------------------------------------------------------

    if use_isort:

        working_source = isort.code(
            working_source,
            profile="black",
            line_length=line_length,
        )

    # ---------------------------------------------------------
    # Standard Black formatting
    # ---------------------------------------------------------

    try:

        working_source = black.format_str(
            working_source,
            mode=black.Mode(
                line_length=line_length,
                string_normalization=True,
                magic_trailing_comma=True,
            ),
        )

    except black.NothingChanged:
        pass

    except (
        black.InvalidInput,
        SyntaxError,
    ) as error:

        raise ValueError(
            "Black could not safely parse "
            f"this Python cell: {error}"
        ) from error

    # ---------------------------------------------------------
    # Custom assignment alignment
    # ---------------------------------------------------------

    if align_assignments:

        working_source = (
            _align_assignments(
                working_source
            )
        )

    # ---------------------------------------------------------
    # SQL inside Python strings
    # ---------------------------------------------------------

    if format_sql_strings:

        working_source, _ = (
            format_embedded_sql(
                working_source,
                dialect=sql_dialect,
            )
        )

    # ---------------------------------------------------------
    # Restore Fabric/IPython magic lines
    # ---------------------------------------------------------

    output_lines = []
    restored_indexes = set()

    for line in working_source.rstrip(
        "\n"
    ).split("\n"):

        match = (
            _MAGIC_PLACEHOLDER.match(
                line
            )
        )

        if match:

            index = int(
                match.group(1)
            )

            if index not in saved_lines:

                raise ValueError(
                    "Unexpected magic placeholder "
                    "generated during formatting."
                )

            output_lines.append(
                saved_lines[index]
            )

            restored_indexes.add(
                index
            )

        else:

            output_lines.append(
                line
            )

    if restored_indexes != set(
        saved_lines
    ):

        raise ValueError(
            "A Fabric/IPython magic line "
            "could not be safely restored. "
            "The cell was not formatted."
        )

    formatted = "\n".join(
        output_lines
    )

    # ---------------------------------------------------------
    # Preserve trailing-newline behaviour
    # ---------------------------------------------------------

    if (
        original.endswith("\n")
        and not formatted.endswith("\n")
    ):

        formatted += "\n"

    if (
        not original.endswith("\n")
        and formatted.endswith("\n")
    ):

        formatted = formatted.rstrip(
            "\n"
        )

    return (
        formatted,
        formatted != original,
    )