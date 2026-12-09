import re


CREDENTIAL_PATTERN = re.compile(
    r"""(?ix)
    \b(
        password |
        passwd |
        client_secret |
        access_token |
        api_key
    )\b
    \s*=
    """
)

SELECT_STAR_PATTERN = re.compile(
    r"\bselect\s+\*",
    re.IGNORECASE,
)


def validate_cell(
    source: str,
    max_cell_lines: int = 150,
) -> list[dict]:

    findings = []

    line_count = len(source.splitlines())

    if line_count > max_cell_lines:
        findings.append({
            "rule_id": "GEN001",
            "severity": "WARNING",
            "message": (
                f"Cell contains {line_count} lines; "
                f"recommended maximum is {max_cell_lines}."
            ),
        })

    if CREDENTIAL_PATTERN.search(source):
        findings.append({
            "rule_id": "SEC001",
            "severity": "ERROR",
            "message": (
                "Possible hardcoded credential detected."
            ),
        })

    if SELECT_STAR_PATTERN.search(source):
        findings.append({
            "rule_id": "SQL001",
            "severity": "WARNING",
            "message": "SELECT * usage detected.",
        })

    return findings