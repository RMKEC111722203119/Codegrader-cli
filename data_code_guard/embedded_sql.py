import ast
import re

from .sql_formatter import format_sql


_DQ3 = '"' * 3
_SQ3 = "'" * 3

# One string literal: [prefix] + """..."""  |  '''...'''  |  "..."  |  '...'
_LITERAL = re.compile(
    r"(?P<prefix>[rRfFbBuU]{0,2})(?:"
    r"(?P<q3>" + _DQ3 + "|" + _SQ3 + r")(?P<b3>.*?)(?P=q3)"
    r"|"
    r"(?P<q1>[\"'])(?P<b1>(?:\\.|(?!(?P=q1))[^\\\n])*)(?P=q1)"
    r")",
    re.DOTALL,
)

# The text must look like a real SQL statement.
_SQL_STATEMENT = re.compile(
    r"""^\s*(?:--[^\n]*\n\s*)*(?:
        select\b.+?\bfrom\b
      | with\b.+?\bas\s*\(
      | create\s+(?:or\s+replace\s+)?(?:temp(?:orary)?\s+)?
            (?:table|view|schema|database)\b
      | insert\s+(?:into|overwrite)\b
      | merge\s+into\b
      | update\s+\S+\s+set\b
      | delete\s+from\b
      | alter\s+table\b
      | drop\s+(?:table|view|schema|database)\b
      | truncate\s+table\b
    )""",
    re.IGNORECASE | re.DOTALL | re.VERBOSE,
)

# Strings passed to these calls are messages, not SQL.
_MESSAGE_CALLS = {
    "print", "display", "displayHTML",
    "log", "debug", "info", "warning", "warn", "error",
    "critical", "exception",
    "Exception", "ValueError", "RuntimeError", "TypeError",
    "KeyError", "AssertionError", "NotImplementedError",
}


def _split_literals(span: str):
    """
    Split source text into string literals separated only by whitespace.
    Returns None if anything else (comments, operators) is present.
    """
    literals = []
    pos = 0

    while pos < len(span):
        if span[pos].isspace():
            pos += 1
            continue

        match = _LITERAL.match(span, pos)

        if not match:
            return None

        literals.append(match)
        pos = match.end()

    return literals or None


def _is_message_argument(node, parents) -> bool:
    parent = parents.get(id(node))

    if not isinstance(parent, ast.Call):
        return False

    func = parent.func

    if isinstance(func, ast.Name):
        return func.id in _MESSAGE_CALLS

    if isinstance(func, ast.Attribute):
        return func.attr in _MESSAGE_CALLS

    return False


def format_embedded_sql(
    source: str,
    dialect: str = "sparksql",
) -> tuple[str, bool]:
    """
    Format SQL inside Python string literals of any quote style,
    including f-strings and implicitly concatenated strings.

    Strings that are not SQL, or cannot be parsed safely,
    are left exactly as they are.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source, False

    parents = {}
    docstring_ids = set()
    inner_ids = set()

    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node

        if isinstance(node, ast.Expr):
            docstring_ids.add(id(node.value))

        if isinstance(node, ast.JoinedStr):
            for child in ast.walk(node):
                if child is not node:
                    inner_ids.add(id(child))

    # (line, byte column) -> string index
    lines = source.split("\n")
    line_starts = [0]
    for line in lines:
        line_starts.append(line_starts[-1] + len(line) + 1)

    def to_index(lineno: int, col_bytes: int) -> int:
        text = lines[lineno - 1].encode("utf-8")[:col_bytes]
        return line_starts[lineno - 1] + len(
            text.decode("utf-8", errors="ignore")
        )

    edits = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Constant, ast.JoinedStr)):
            continue

        if isinstance(node, ast.Constant) and not isinstance(node.value, str):
            continue

        if id(node) in docstring_ids or id(node) in inner_ids:
            continue

        if getattr(node, "end_lineno", None) is None:
            continue

        if _is_message_argument(node, parents):
            continue

        start = to_index(node.lineno, node.col_offset)
        end = to_index(node.end_lineno, node.end_col_offset)

        literals = _split_literals(source[start:end])

        if not literals:
            continue

        # All pieces must use the same prefix (f / r / none).
        prefixes = {m.group("prefix").lower() for m in literals}

        if len(prefixes) != 1:
            continue

        prefix = literals[0].group("prefix")

        if "b" in prefix.lower() or "u" in prefix.lower():
            continue

        single_literal = len(literals) == 1
        bodies = []
        unsafe = False

        for match in literals:
            is_triple = match.group("q3") is not None

            body = (
                match.group("b3") if is_triple else match.group("b1")
            )

            # Backslash escapes: only keep them for one triple-quoted
            # string, where the original text is reused untouched.
            if "\\" in body and not (single_literal and is_triple):
                unsafe = True
                break

            bodies.append(body)

        if unsafe:
            continue

        body = "".join(bodies)
        core = body.strip()

        if not core or core[-1] in ".!?:":
            continue

        if not _SQL_STATEMENT.match(core):
            continue

        try:
            formatted, changed = format_sql(core, dialect)
        except Exception:
            # Not parsable SQL: leave this string unchanged.
            continue

        if not changed:
            continue

        formatted = formatted.strip()

        first = literals[0]

        if single_literal and first.group("q3") is not None:
            # Already triple-quoted: keep quotes and surrounding whitespace.
            quote = first.group("q3")
            leading = body[: len(body) - len(body.lstrip())]
            trailing = body[len(body.rstrip()):]

            new_literal = (
                f"{prefix}{quote}{leading}{formatted}{trailing}{quote}"
            )

        else:
            # Single/double-quoted or concatenated strings become
            # one triple-quoted string so the SQL can span lines.
            if _DQ3 in formatted:
                continue

            new_literal = f"{prefix}{_DQ3}\n{formatted}\n{_DQ3}"

        edits.append((start, end, new_literal))

    if not edits:
        return source, False

    result = source

    for start, end, new_literal in sorted(edits, reverse=True):
        result = result[:start] + new_literal + result[end:]

    # Safety: the result must still be valid Python.
    try:
        ast.parse(result)
    except SyntaxError:
        return source, False

    return result, result != source