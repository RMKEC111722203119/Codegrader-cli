---
name: setup-checks
description: Set up the Checks CLI from its GitHub repository and install the run-checks skill for this user across projects. Use when asked to install or set up Checks on this machine.
argument-hint: <GitHub repository URL>
---

# Set up Checks from GitHub

This is a one-time setup workflow. Clone or update the Checks package from the user's chosen GitHub repository, install its CLI for the current user, and copy the run-checks skill into the user's personal Claude Code skills folder. After setup, the `checks` command is available in terminals for this user and `/run-checks` is available across their Claude Code projects.

## Get the source

1. Use the GitHub repository URL supplied in `$ARGUMENTS` or in the user's message. Accept HTTPS or SSH Git URLs. If no URL is provided, ask for it before proceeding.
2. Clone the repository into a stable user-owned folder so future setup runs can update it:
   - Windows: `%USERPROFILE%\.checks-cli-source`
   - macOS/Linux: `~/.local/share/checks-cli-source`
3. If that folder is already a Git clone, confirm its `origin` matches the requested URL before running `git pull --ff-only`. Never delete or replace a folder whose origin differs; ask the user where to clone instead.
4. Find the package root: the folder containing `pyproject.toml`, `checks_cli/`, and `skills/run-checks/SKILL.md`. The package may be at the repository root or inside a `checks-cli` subfolder. Confirm the project name in `pyproject.toml` is `checks-cli`. If these files are missing, stop and explain that the GitHub repository must contain the extracted package files, not only the ZIP archive.

## Install for the current user

1. Confirm Python 3.11 or newer is installed. Use `py --version` on Windows and `python3 --version` on macOS/Linux. Do not install Python or change system settings.
2. Check for `pipx`. If missing, install it without administrator privileges:
   - Windows: `py -m pip install --user pipx`, then `py -m pipx ensurepath`.
   - macOS: if Homebrew is installed, run `brew install pipx`, then `pipx ensurepath`. Otherwise show the user the pipx installation options and stop before any system-level changes.
   - Linux: use the system's supported pipx package manager if it can install for this user. Do not use `sudo`; if administrator access is required, explain the prerequisite and stop.
3. Install or refresh the CLI from the verified package folder using `pipx install --force <package-root>`. If the `pipx` command is not on PATH but the module is available, use `py -m pipx` on Windows or `python3 -m pipx` on macOS/Linux.
4. Run `pipx ensurepath` (or the equivalent module command) so new terminals can find `checks`.
5. Copy `skills/run-checks/SKILL.md` from the verified package root into the user's personal Claude Code skill location:
   - Windows: `%USERPROFILE%\.claude\skills\run-checks\SKILL.md`
   - macOS/Linux: `~/.claude/skills/run-checks/SKILL.md`
   Create the parent directory if needed. Replace only this skill file when refreshing setup.
6. Verify with `checks --version` and `data-code-guard --help` (both commands are installed by the same package). If this shell cannot yet find the command after `pipx ensurepath`, tell the user to open a new terminal and restart Claude Code so PATH changes and the new personal skill are loaded.

## Finish

Tell the user setup is complete and show the installed version. From then on, they can open any project and ask Claude to run and fix checks, or invoke `/run-checks`. Setup is per user, not per project. Rerunning `/setup-checks <GitHub URL>` pulls the latest repository code and refreshes the installed CLI and skill.

Do not scan or edit the project where setup was requested. Do not commit or push. Use only the GitHub URL the user provided, and do not expose credentials embedded in a remote URL.
