---
name: run-checks
description: Run code standards checks on the current project, inspect findings by file, fix actionable issues, and rerun. Use when asked to check, scan, review, or fix project standards.
---

# Run checks and work through findings

Use the installed `checks` terminal command to scan the project the user names. The scanner reports findings; use project access to inspect and, when requested, edit source files.

## Workflow

1. Confirm the current directory is the requested project and run `checks --version`. If unavailable, tell the user to run the setup skill with the Checks GitHub repository URL. Do not install from an unverified source.
2. Follow the user's requested scope. If they ask for a report or scan only, do not edit source files. Otherwise, scan and fix actionable findings.
3. Choose a report directory outside the scanned project, such as `../checks-report`. If that folder already has reports they may need, choose another sibling folder. Run all checks unless the user selects or excludes checks.
4. Read the overall status and totals from `results.json`. Use `findings.csv` to group findings by file. Inspect source context before changing anything. For a large report, summarize findings by file and check; avoid loading the full report into the conversation.
5. Fix confirmed issues in batches by file. Preserve intended behavior and project conventions. Verify evidence against source context. Skip or explain likely false positives and ambiguous findings rather than forcing a change.
6. Rerun the same scan after fixes. Review the new report and address additional actionable findings. Stop when clean or when remaining findings are false positives, ambiguous, or need a product decision.
7. Report changed files, final scan status, unresolved findings or scan errors, and the report folder. Do not commit or push unless asked.

## Examples

Scan the current project and fix actionable issues:

```bash
checks scan . --output-dir ../checks-report
```

Run selected checks only:

```bash
checks scan . --include T01 --include T08 --output-dir ../checks-report
```

Skip one check:

```bash
checks scan . --exclude T08 --output-dir ../checks-report
```

Scan another project:

```bash
checks scan ../data-pipeline --output-dir ../data-pipeline-checks-report
```

List available checks:

```bash
checks list
```

When the user asks for findings only, run the scan and report the results without edits. Exit code `0` means no findings, `1` means findings were reported, and `2` means an execution or configuration error occurred. Findings are in `findings.csv` and `results.json`; strengths reports are signals, not proof that the project is defect-free.
