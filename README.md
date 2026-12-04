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

## Results

Exit codes: `0` means no findings, `1` means findings were reported, and `2` means a check or configuration error occurred. The scanner itself does not edit project files; Claude edits only when requested.
