import os
import pathlib
import types
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any, TypedDict

from asciidoctest.core import (
    ExecutableBlock,
    LanguageRunner,
    TestFailureDetail,
    iter_module_docstrings,
    load_module_from_path,
    resolve_module,
)
from asciidoctest.parser import extract_docstring_tests, find_docstrings_in_py_file
from asciidoctest.runner import AsciiDocTestFailure, _DocumentState, run_test_blocks


class TestSuiteResult(TypedDict):
    """Aggregate result returned by programmatic test runners."""

    total: int
    passed: int
    failed: int
    failures: list[TestFailureDetail]


def extract_and_run_docstring_tests(
    source_path_or_module: str | pathlib.Path | types.ModuleType,
    mode: str = "explicit",
    fail_fast: bool = True,
    language_runners: dict[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """
    Extracts and executes AsciiDoc doctests directly from Python source files,
    directories, or loaded module objects with per-symbol scope isolation.

    Returns a :class:`TestSuiteResult` with keys: ``total``, ``passed``,
    ``failed``, ``failures``.

    When *fail_fast* is ``True`` (the default), raises
    :exc:`AsciiDocTestFailure` upon the first test block failure.  When
    ``False``, all blocks are run and every failure is collected into
    ``result["failures"]`` without raising.
    """
    stats: TestSuiteResult = {"total": 0, "passed": 0, "failed": 0, "failures": []}

    if isinstance(source_path_or_module, types.ModuleType):
        _run_tests_on_module(
            source_path_or_module,
            mode=mode,
            stats=stats,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )
        return stats

    if isinstance(source_path_or_module, str) and not os.path.exists(
        source_path_or_module
    ):
        try:
            mod = resolve_module(source_path_or_module)
            _run_tests_on_module(
                mod,
                mode=mode,
                stats=stats,
                fail_fast=fail_fast,
                language_runners=language_runners,
                context_factory=context_factory,
            )
            return stats
        except (ImportError, ModuleNotFoundError, ValueError, AttributeError) as e:
            raise ValueError(
                f"Invalid source path or module: {source_path_or_module}"
            ) from e

    if isinstance(source_path_or_module, (str, pathlib.Path)):
        path = pathlib.Path(source_path_or_module).resolve()
        if path.is_file() and path.suffix == ".py":
            _run_tests_on_py_file(
                path,
                mode=mode,
                stats=stats,
                fail_fast=fail_fast,
                language_runners=language_runners,
                context_factory=context_factory,
            )
        elif path.is_dir():
            for py_file in sorted(path.rglob("*.py")):
                _run_tests_on_py_file(
                    py_file,
                    mode=mode,
                    stats=stats,
                    fail_fast=fail_fast,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
        else:
            raise ValueError(f"Invalid source path or module: {source_path_or_module}")
    else:
        raise ValueError(f"Invalid source path or module: {source_path_or_module}")

    return stats


def run_adoc_tests(
    source: str | pathlib.Path | types.ModuleType,
    *,
    setup_globs: dict[str, Any] | None = None,
    mode: str = "explicit",
    fail_fast: bool = False,
    language_runners: dict[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """
    Programmatic runner for AsciiDoc tests.  Accepts an ``.adoc`` file path,
    a ``.py`` file path, a directory path, a loaded ``ModuleType``, or a raw
    AsciiDoc content string (used when the value does not correspond to an
    existing filesystem path).

    Returns a :class:`TestSuiteResult` without requiring pytest.  Unlike
    :func:`extract_and_run_docstring_tests`, the default for *fail_fast* here
    is ``False`` so that callers get a complete picture of all failures.

    Parameters
    ----------
    source:
        An ``.adoc`` path, ``.py`` path, directory, a loaded module, or a raw
        AsciiDoc string.
    setup_globs:
        Optional mapping of names pre-injected into every test block's globals.
    mode:
        Passed through to the underlying parser (``"explicit"`` or ``"eager"``).
    fail_fast:
        When ``True``, re-raises :exc:`AsciiDocTestFailure` on the first block
        failure.  When ``False`` (the default), all failures are collected.
    """
    stats: TestSuiteResult = {"total": 0, "passed": 0, "failed": 0, "failures": []}
    globs: dict[str, Any] = dict(setup_globs) if setup_globs else {}

    if isinstance(source, types.ModuleType):
        _run_tests_on_module(
            source,
            mode=mode,
            stats=stats,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )
        return stats

    # Guard: if source is a multi-line string it cannot be a filesystem path.
    # Passing such a string to pathlib.Path().exists() raises OSError (ENAMETOOLONG)
    # on Linux/Windows when the string is very long.
    if isinstance(source, str) and "\n" in source:
        _run_adoc_content(
            source,
            name="<string>",
            globs=globs,
            mode=mode,
            fail_fast=fail_fast,
            stats=stats,
            language_runners=language_runners,
            context_factory=context_factory,
        )
        return stats

    path = pathlib.Path(source) if not isinstance(source, pathlib.Path) else source

    if path.exists():
        if path.suffix == ".adoc":
            content = path.read_text("utf-8")
            _run_adoc_content(
                content,
                name=str(path),
                globs=globs,
                mode=mode,
                fail_fast=fail_fast,
                stats=stats,
                language_runners=language_runners,
                context_factory=context_factory,
            )
        elif path.suffix == ".py":
            _run_tests_on_py_file(
                path,
                mode=mode,
                stats=stats,
                fail_fast=fail_fast,
                language_runners=language_runners,
                context_factory=context_factory,
            )
        elif path.is_dir():
            for adoc_file in sorted(path.rglob("*.adoc")):
                content = adoc_file.read_text("utf-8")
                _run_adoc_content(
                    content,
                    name=str(adoc_file),
                    globs=globs,
                    mode=mode,
                    fail_fast=fail_fast,
                    stats=stats,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
            for py_file in sorted(path.rglob("*.py")):
                _run_tests_on_py_file(
                    py_file,
                    mode=mode,
                    stats=stats,
                    fail_fast=fail_fast,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
    else:
        # Treat as raw AsciiDoc content string
        _run_adoc_content(
            str(source),
            name="<string>",
            globs=globs,
            mode=mode,
            fail_fast=fail_fast,
            stats=stats,
            language_runners=language_runners,
            context_factory=context_factory,
        )

    return stats


def _run_adoc_content(
    content: str,
    *,
    name: str,
    globs: dict[str, Any],
    mode: str,
    fail_fast: bool,
    stats: TestSuiteResult,
    language_runners: dict[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> None:
    """Run all test blocks in a raw AsciiDoc string, updating *stats* in place."""
    from asciidoctest.parser import parse_adoc_tests

    blocks = parse_adoc_tests(content, mode=mode)
    block_globs = dict(globs)
    document = _DocumentState(globs)
    for block in blocks:
        stats["total"] += 1
        try:
            run_test_blocks(
                [block],
                block_globs,
                language_runners,
                context_factory,
                _document=document,
            )
            stats["passed"] += 1
        except AsciiDocTestFailure as e:
            if fail_fast:
                e.source = name
                raise
            stats["failed"] += 1
            detail: TestFailureDetail = {
                "lineno": e.detail["lineno"]
                if e.detail is not None
                else getattr(block, "line_number", 0),
                "got": e.detail["got"] if e.detail is not None else "",
                "want": e.detail["want"] if e.detail is not None else "",
                "name": name,
                "message": str(e),
            }
            stats["failures"].append(detail)


def _run_tests_on_py_file(
    path: pathlib.Path,
    mode: str,
    stats: TestSuiteResult,
    language_runners: dict[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = True,
) -> None:
    docstrings = find_docstrings_in_py_file(path)
    if not docstrings:
        return

    from asciidoctest.core import TestFailureDetail

    try:
        module = load_module_from_path(path)
    except Exception as e:
        raise RuntimeError(f"Error executing module {path}: {e}") from e

    for name, _lineno, docstring in docstrings:
        tests = extract_docstring_tests(docstring, mode=mode)
        if tests:
            stats["total"] += 1
            globals_copy = dict(module.__dict__)
            try:
                run_test_blocks(
                    tests,
                    globals_copy,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
                stats["passed"] += 1
            except AsciiDocTestFailure as e:
                full_name = f"[{path}:{name}]"
                if fail_fast:
                    raise AsciiDocTestFailure(
                        f"{full_name} {e}", detail=e.detail
                    ) from None
                stats["failed"] += 1
                detail: TestFailureDetail = {
                    "lineno": e.detail["lineno"] if e.detail is not None else 0,
                    "got": e.detail["got"] if e.detail is not None else "",
                    "want": e.detail["want"] if e.detail is not None else "",
                    "name": full_name,
                    "message": str(e),
                }
                stats["failures"].append(detail)


def _run_tests_on_module(
    mod: types.ModuleType,
    mode: str,
    stats: TestSuiteResult,
    language_runners: dict[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = True,
) -> None:
    for name, docstring in iter_module_docstrings(mod):
        tests = extract_docstring_tests(docstring, mode=mode)
        if tests:
            stats["total"] += 1
            globals_copy = dict(mod.__dict__)
            try:
                run_test_blocks(
                    tests,
                    globals_copy,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
                stats["passed"] += 1
            except AsciiDocTestFailure as e:
                label = f"[{name}]"
                if fail_fast:
                    raise AsciiDocTestFailure(f"{label} {e}", detail=e.detail) from None
                stats["failed"] += 1
                detail: TestFailureDetail = {
                    "lineno": e.detail["lineno"] if e.detail is not None else 0,
                    "got": e.detail["got"] if e.detail is not None else "",
                    "want": e.detail["want"] if e.detail is not None else "",
                    "name": label,
                    "message": str(e),
                }
                stats["failures"].append(detail)
