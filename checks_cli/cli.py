"""Friendly command-line interface for the bundled checks."""
from __future__ import annotations

import argparse
import sys

from . import orchestrator


def main() -> int:
    parser = argparse.ArgumentParser(prog="checks", description="Run the bundled code checks")
    parser.add_argument("--version", action="version", version="checks 1.0.0")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("list", help="list available checks")
    scan = commands.add_parser("scan", help="scan a project folder")
    scan.add_argument("target", nargs="?", default=".", help="project folder (default: current folder)")
    scan.add_argument("--include", action="append", default=[], help="check ID, name, or folder; repeatable")
    scan.add_argument("--exclude", action="append", default=[], help="check ID, name, or folder; repeatable")
    scan.add_argument("--include-file", action="append", default=[], help="file glob to include; repeatable")
    scan.add_argument("--exclude-file", action="append", default=[], help="file glob to exclude; repeatable")
    scan.add_argument("--output-dir", default="checks-report", help="report folder (default: checks-report)")
    scan.add_argument("--max-parallel", type=int, default=4, help="maximum checks to run at once")
    args = parser.parse_args()
    if args.command == "list":
        sys.argv = ["checks", "--list"]
        return orchestrator.main()
    if args.command == "scan":
        forwarded = ["checks", "--target", args.target, "--output-dir", args.output_dir,
                     "--max-parallel", str(args.max_parallel)]
        for value in args.include:
            forwarded.extend(["--include-test", value])
        for value in args.exclude:
            forwarded.extend(["--exclude-test", value])
        for value in args.include_file:
            forwarded.extend(["--include-file", value])
        for value in args.exclude_file:
            forwarded.extend(["--exclude-file", value])
        sys.argv = forwarded
        return orchestrator.main()
    parser.print_help()
    return 0
