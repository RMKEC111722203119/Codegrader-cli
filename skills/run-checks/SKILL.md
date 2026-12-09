---
name: run-checks
description: Run code standards checks (including the Data Code Guard formatting standard) on the current project, inspect findings by file, ask before fixing, apply the approved fixes, and rerun. Use when asked to check, scan, review, format, standardise or fix project standards.
---

# Run checks, ask, fix, rerun

Two commands are installed together by the setup skill:

- `checks` - the code standards scanner. It reports findings; Claude fixes the actionable ones by editing source.
- `data-code-guard` - the formatting standard for Fabric notebooks stored in Git (Black for Python/PySpark, SQLFluff for SQL and SQL inside Python). `data-code-guard check` reports, `data-code-guard fix` previews and applies. The same formatting is also reported by check T29 inside `checks scan`.

**Never change a file before the user has said yes.** Scanning and previewing are always allowed; fixing is not.

## Workflow

1. Confirm the current directory is the requested project and run `checks --version` and `data-code-guard --help`. If either is unavailable, tell the user to run the setup skill with the Checks GitHub repository URL. Do not install from an unverified source.
2. Follow the user's requested scope. If they ask for a report or scan only, do not edit source files: do steps 3-4 and stop. Otherwise continue to step 5.
3. Choose a report directory outside the scanned project, such as `../checks-report`. If that folder already has reports they may need, choose another sibling folder. Run all checks unless the user selects or excludes checks. Then run the formatting preview, which changes nothing:
   ```bash
   checks scan . --output-dir ../checks-report
   data-code-guard fix . --report-dir ../data-code-guard-report
   ```
4. Read the overall status and totals from `results.json`. Use `findings.csv` to group findings by file. Inspect source context before judging anything. For a large report, summarize by file and check; avoid loading the full report into the conversation. From the formatting preview report: cells to format, how many are safe to apply, how many are held back, cells skipped, and the diff folder.
5. **Ask before fixing.** Summarise what you found, then ask the user (AskUserQuestion), one decision each:
   - "Apply formatting to N cells in M notebooks?" - Apply / Show me the diffs first / Skip. The diffs are in `../data-code-guard-report/diffs`.
   - "Fix these checks findings?" - name the findings you propose to fix (file and check) and say what you will leave alone and why. Options: Fix all of those / Let me choose / Skip.
   Do nothing until they answer.
6. **Apply only what was approved.**
   - Checks fixes first: fix confirmed issues in batches by file, preserving intended behavior and project conventions. Skip or explain likely false positives and ambiguous findings rather than forcing a change.
   - Then formatting, because edits can disturb formatting. Preview again so the numbers match what was approved, then run:
     ```bash
     data-code-guard fix . --apply --report-dir ../data-code-guard-report
     ```
     Inside a Git repository Git is the backup. Outside one, add `--backup-dir ../backup` (the command refuses to write otherwise). Cells reported as "held back" are never applied automatically; list them for the user.
7. Rerun the same scan after fixes and compare with the first run. Address additional actionable findings only within what the user approved; ask again for anything new. Stop when clean or when what remains is a false positive, ambiguous, or needs a product decision.
8. Report changed files, final scan status, the before/after totals, held-back and skipped cells, unresolved findings or scan errors, and the report folders. Do not commit or push unless asked.

## Examples

Scan the current project and fix actionable issues (asking first):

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

Formatting only: report, then preview the fix:

```bash
data-code-guard check . --report-dir ../data-code-guard-report
data-code-guard fix . --report-dir ../data-code-guard-report
```

Scan another project:

```bash
checks scan ../data-pipeline --output-dir ../data-pipeline-checks-report
```

List available checks:

```bash
checks list
```

## Things to know

- Exit code `0` means no findings, `1` means findings were reported, and `2` means an execution or configuration error occurred. Findings are in `findings.csv` and `results.json`; strengths reports are signals, not proof that the project is defect-free.
- `data-code-guard fix` only applies changes that are whitespace, keyword case and line layout. It checks each cell before writing and holds back anything else. It never applies a change that removes a trailing semicolon (for example `spark.sql(query);`). Cells that cannot be parsed are skipped and reported, and `.sql` notebooks are not processed.
- Findings about `CREATE OR REPLACE` / full refresh, complexity and `SELECT *` are design-level. Report them; do not rewrite pipelines to resolve them without an explicit decision.
