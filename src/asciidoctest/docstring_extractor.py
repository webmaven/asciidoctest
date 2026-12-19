import os
import pathlib
import types
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

from asciidoctest.core import (
    ExecutableBlock,
    ExecutionMode,
    LanguageRunner,
    TestFailureDetail,
    TestSuiteResult,
    iter_module_docstrings,
    load_module_from_path,
    resolve_module,
)
from asciidoctest.parser import (
    extract_blocks,
    extract_blocks_file,
    extract_docstring_tests,
    find_docstrings_in_py_file,
)
from asciidoctest.runner import AsciiDocTestFailure, run_blocks


@dataclass(slots=True)
class _SuiteAccumulator:
    total: int = 0
    passed: int = 0
    failed: int = 0
    failures: list[TestFailureDetail] = field(default_factory=list)

    def add_result(self, result: TestSuiteResult) -> None:
        self.total += result.total
        self.passed += result.passed
        self.failed += result.failed
        self.failures.extend(result.failures)

    def to_result(self) -> TestSuiteResult:
        return TestSuiteResult(
            total=self.total,
            passed=self.passed,
            failed=self.failed,
            failures=tuple(self.failures),
        )


def run_docstrings(
    target: str | os.PathLike[str] | types.ModuleType,
    *,
    mode: ExecutionMode = "explicit",
    fail_fast: bool = False,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """
    Extract and execute AsciiDoc doctests from Python source files,
    directories, module names, or loaded module objects with per-symbol scope isolation.

    When *fail_fast* is ``True``, raises :exc:`AsciiDocTestFailure` upon the
    first test block failure.  When ``False`` (the default), all blocks are run
    and every failure is collected into ``result.failures``.
    """
    acc = _SuiteAccumulator()

    if isinstance(target, types.ModuleType):
        _run_tests_on_module(
            target,
            mode=mode,
            acc=acc,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )
        return acc.to_result()

    if isinstance(target, str) and not os.path.exists(target):
        try:
            mod = resolve_module(target)
        except (ImportError, ModuleNotFoundError, ValueError, AttributeError) as e:
            raise ValueError(f"Invalid source path or module: {target}") from e
        _run_tests_on_module(
            mod,
            mode=mode,
            acc=acc,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )
        return acc.to_result()

    if isinstance(target, (str, os.PathLike)):
        path = pathlib.Path(target).resolve()
        if path.is_file() and path.suffix == ".py":
            _run_tests_on_py_file(
                path,
                mode=mode,
                acc=acc,
                fail_fast=fail_fast,
                language_runners=language_runners,
                context_factory=context_factory,
            )
        elif path.is_dir():
            for py_file in sorted(path.rglob("*.py")):
                _run_tests_on_py_file(
                    py_file,
                    mode=mode,
                    acc=acc,
                    fail_fast=fail_fast,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
        else:
            raise ValueError(f"Invalid source path or module: {target}")
    else:
        raise ValueError(f"Invalid source path or module: {target}")

    return acc.to_result()


def run_adoc(
    source_or_path: str | os.PathLike[str],
    *,
    is_path: bool | None = None,
    globs: dict[str, Any] | None = None,
    mode: ExecutionMode = "explicit",
    fail_fast: bool = False,
    preprocess_directives: bool = False,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """
    Programmatic runner for AsciiDoc documents.

    Accepts an ``.adoc`` file path, a directory of ``.adoc`` files, or a raw
    AsciiDoc content string.
    """
    if is_path is True:
        treat_as_path = True
    elif is_path is False:
        treat_as_path = False
    elif isinstance(source_or_path, os.PathLike):
        treat_as_path = True
    elif "\n" in source_or_path or "\r" in source_or_path:
        treat_as_path = False
    else:
        treat_as_path = pathlib.Path(source_or_path).exists()

    seed_globs: dict[str, Any] = dict(globs) if globs else {}

    if treat_as_path:
        path = pathlib.Path(source_or_path)
        if not path.exists():
            raise FileNotFoundError(f"AsciiDoc path not found: {path}")
        if path.is_dir():
            acc = _SuiteAccumulator()
            for adoc_file in sorted(path.rglob("*.adoc")):
                blocks = extract_blocks_file(
                    adoc_file,
                    mode=mode,
                    preprocess_directives=preprocess_directives,
                )
                acc.add_result(
                    run_blocks(
                        blocks,
                        globs=dict(seed_globs),
                        fail_fast=fail_fast,
                        language_runners=language_runners,
                        context_factory=context_factory,
                    )
                )
            return acc.to_result()

        blocks = extract_blocks_file(
            path,
            mode=mode,
            preprocess_directives=preprocess_directives,
        )
        return run_blocks(
            blocks,
            globs=seed_globs,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )

    blocks = extract_blocks(
        str(source_or_path),
        mode=mode,
        preprocess_directives=preprocess_directives,
    )
    return run_blocks(
        blocks,
        globs=seed_globs,
        fail_fast=fail_fast,
        language_runners=language_runners,
        context_factory=context_factory,
    )


def _execute_docstring_tests(
    *,
    label: str,
    docstring: str,
    module_dict: Mapping[str, Any],
    mode: ExecutionMode,
    acc: _SuiteAccumulator,
    fail_fast: bool,
    language_runners: Mapping[str, LanguageRunner] | None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None,
) -> None:
    tests = extract_docstring_tests(docstring, mode=mode)
    if not tests:
        return

    acc.total += 1
    globals_copy = dict(module_dict)
    try:
        res = run_blocks(
            tests,
            globs=globals_copy,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )
    except AsciiDocTestFailure as e:
        raise AsciiDocTestFailure(f"{label} {e}", detail=e.detail) from None

    if res.failed == 0:
        acc.passed += 1
    else:
        acc.failed += 1
        for detail in res.failures:
            acc.failures.append(
                TestFailureDetail(
                    lineno=detail.lineno,
                    got=detail.got,
                    want=detail.want,
                    name=label,
                    message=detail.message,
                )
            )


def _run_tests_on_py_file(
    path: pathlib.Path,
    mode: ExecutionMode,
    acc: _SuiteAccumulator,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = False,
) -> None:
    docstrings = find_docstrings_in_py_file(path)
    if not docstrings:
        return

    try:
        module = load_module_from_path(path)
    except Exception as e:
        raise RuntimeError(f"Error executing module {path}: {e}") from e

    for name, _lineno, docstring in docstrings:
        _execute_docstring_tests(
            label=f"[{path}:{name}]",
            docstring=docstring,
            module_dict=module.__dict__,
            mode=mode,
            acc=acc,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )


def _run_tests_on_module(
    mod: types.ModuleType,
    mode: ExecutionMode,
    acc: _SuiteAccumulator,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = False,
) -> None:
    for name, docstring in iter_module_docstrings(mod):
        _execute_docstring_tests(
            label=f"[{name}]",
            docstring=docstring,
            module_dict=mod.__dict__,
            mode=mode,
            acc=acc,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
        )
