# Checks CLI for Claude Code

This package contains the CLI, the bundled checks, and two Claude Code skills:

- `setup-checks`: fetches this package from GitHub, installs the CLI for the current user, and installs the run skill globally.
- `run-checks`: scans projects, reviews findings by file, applies requested fixes, and reruns checks.

## Put this package on GitHub

1. Extract this ZIP.
2. Create or choose a GitHub repository. Put the **contents inside the `checks-cli` folder** at the repository root, including `pyproject.toml`, `checks_cli/`, `skills/`, and the hidden `.claude/` folder. Do not upload only the ZIP archive if you want Claude to clone and install the package.
3. Commit and push the files. The repository must be reachable by Git (public, or private with Git access already configured).

You can also attach the ZIP as a release download. In that case, extract it and upload the contents of its `checks-cli` folder to a GitHub repository before using the setup skill.

## One-time setup with Claude

In Claude Code, provide the `setup-checks` skill file and the GitHub repository URL, for example:

> Use the setup-checks skill to install Checks from `https://github.com/OWNER/REPO.git` for my user account.

Or, when working in the cloned repository, invoke `/setup-checks https://github.com/OWNER/REPO.git`.

Claude clones the source into a stable per-user folder, installs the `checks` command using pipx, and copies `run-checks` into the user's personal Claude Code skills folder. Python 3.11 or newer is required. The setup is per user, not per project. Claude may need to restart once to load the new skill and PATH.

## After setup

Use the checks in any project or terminal for that Windows/macOS/Linux user:

```bash
checks list
checks scan . --output-dir ../checks-report
checks scan . --include T01 --include T08 --output-dir ../checks-report
checks scan ../data-pipeline --output-dir ../data-pipeline-checks-report
```

Ask Claude: “Run all checks, group findings by file, fix actionable issues, and rescan.” To get a report without edits, say so explicitly. Reports contain `results.json`, `findings.csv`, `strengths.json`, and `strengths.csv`; keep the output folder outside the scanned project.

To update later, provide the same setup skill again or invoke `/setup-checks <GitHub repository URL>`. It pulls the latest source and refreshes the installed CLI and skill.

## Data Code Guard (formatting standard)

The same package also installs `data-code-guard`, the Fabric notebook formatting standard (Black for Python and
PySpark, SQLFluff for Spark SQL, T-SQL and SQL inside Python). It works on notebooks stored in Git
(`notebook-content.py`).

```bash
data-code-guard check <project> --report-dir ../data-code-guard-report   # report only
data-code-guard fix   <project> --report-dir ../data-code-guard-report   # preview, changes nothing
data-code-guard fix   <project> --apply                                  # write the changes once confirmed
```

- **Check T29 (Code Formatting Standard)** reports the same formatting findings inside `checks scan`, one per cell that would be reformatted. It only reports.
- **`fix` asks first.** Without `--apply` it previews and writes a diff per cell; in an interactive terminal it then asks `[y/N]`. Each change is verified (same syntax tree for Python; whitespace and keyword case only for SQL) and anything else is held back. Git is the backup; outside a Git repository `--backup-dir` is required.
- **`run-checks` skill** now runs `checks` and `data-code-guard` together and asks before applying any fix.
- The formatter code is in `data_code_guard/`; its tests are in `tests/` (`python -m unittest discover -s tests`).

## Results

Exit codes: `0` means no findings, `1` means findings were reported, and `2` means a check or configuration error occurred. The scanner itself does not edit project files; Claude edits only when requested.
