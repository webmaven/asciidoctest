"""Run AsciiDoc examples from the command line."""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from asciidoctest import AsciiDocTestFailure, run_adoc_tests


def _source(value: str) -> Path:
    path = Path(value)
    if path.is_dir() or (path.is_file() and path.suffix in {".adoc", ".py"}):
        return path
    raise argparse.ArgumentTypeError(
        f"expected a .adoc file, .py file, or directory: {path}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run tests in the given paths and return a process exit code."""
    parser = argparse.ArgumentParser(
        prog="asciidoctest",
        description="Run tests in trusted AsciiDoc files and Python docstrings.",
    )
    parser.add_argument(
        "paths", nargs="+", type=_source, help=".adoc file, .py file, or directory"
    )
    parser.add_argument("--mode", choices=("explicit", "eager"), default="explicit")
    parser.add_argument(
        "--fail-fast",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="stop on the first failure (default: enabled)",
    )
    args = parser.parse_args(argv)

    passed = failed = 0
    for path in args.paths:
        try:
            result = run_adoc_tests(path, mode=args.mode, fail_fast=args.fail_fast)
        except (AsciiDocTestFailure, OSError, UnicodeError, SyntaxError) as exc:
            source = exc.source if isinstance(exc, AsciiDocTestFailure) else None
            print(f"{source or path}: {exc}", file=sys.stderr)
            return 1
        passed += result["passed"]
        failed += result["failed"]
        for failure in result["failures"]:
            print(f"{failure['name']}: {failure['message']}", file=sys.stderr)

    print(f"{passed} passed, {failed} failed")
    return int(failed > 0)
