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
    mode: ExecutionMode | None = "explicit",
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
    source: str,
    *,
    base_dir: str | os.PathLike[str] | None = None,
    globs: dict[str, Any] | None = None,
    mode: ExecutionMode | None = "explicit",
    fail_fast: bool = False,
    preprocess_directives: bool = False,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """Parse raw AsciiDoc *source* string and execute its test blocks."""
    blocks = extract_blocks(
        source,
        mode=mode,
        preprocess_directives=preprocess_directives,
        base_dir=base_dir,
    )
    return run_blocks(
        blocks,
        globs=globs,
        fail_fast=fail_fast,
        language_runners=language_runners,
        context_factory=context_factory,
    )


def _with_source(result: TestSuiteResult, source: str) -> TestSuiteResult:
    if not result.failures:
        return result
    return TestSuiteResult(
        total=result.total,
        passed=result.passed,
        failed=result.failed,
        failures=tuple(
            TestFailureDetail(
                lineno=d.lineno,
                got=d.got,
                want=d.want,
                name=d.name,
                message=d.message,
                source=d.source or source,
            )
            for d in result.failures
        ),
    )


def run_adoc_file(
    path: str | os.PathLike[str],
    *,
    globs: dict[str, Any] | None = None,
    mode: ExecutionMode | None = "explicit",
    fail_fast: bool = False,
    preprocess_directives: bool = False,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """Execute AsciiDoc test blocks from a ``.adoc`` file or directory of ``.adoc`` files."""
    resolved = pathlib.Path(path)
    if not resolved.exists():
        raise FileNotFoundError(f"AsciiDoc path not found: {resolved}")

    if resolved.is_dir():
        acc = _SuiteAccumulator()
        for adoc_file in sorted(resolved.rglob("*.adoc")):
            blocks = extract_blocks_file(
                adoc_file,
                mode=mode,
                preprocess_directives=preprocess_directives,
            )
            result = run_blocks(
                blocks,
                globs=globs,
                fail_fast=fail_fast,
                language_runners=language_runners,
                context_factory=context_factory,
            )
            acc.add_result(_with_source(result, str(adoc_file)))
        return acc.to_result()

    blocks = extract_blocks_file(
        resolved,
        mode=mode,
        preprocess_directives=preprocess_directives,
    )
    result = run_blocks(
        blocks,
        globs=globs,
        fail_fast=fail_fast,
        language_runners=language_runners,
        context_factory=context_factory,
    )
    return _with_source(result, str(resolved))


def _run_extracted_docstring_blocks(
    *,
    label: str,
    tests: list[ExecutableBlock],
    module_dict: Mapping[str, Any],
    acc: _SuiteAccumulator,
    fail_fast: bool,
    language_runners: Mapping[str, LanguageRunner] | None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None,
    source: str | None = None,
) -> None:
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
                    source=detail.source or source,
                )
            )


def _execute_docstring_tests(
    *,
    label: str,
    docstring: str,
    module_dict: Mapping[str, Any],
    mode: ExecutionMode | None,
    acc: _SuiteAccumulator,
    fail_fast: bool,
    language_runners: Mapping[str, LanguageRunner] | None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None,
    source: str | None = None,
) -> None:
    tests = extract_docstring_tests(docstring, mode=mode)
    if not tests:
        return
    _run_extracted_docstring_blocks(
        label=label,
        tests=tests,
        module_dict=module_dict,
        acc=acc,
        fail_fast=fail_fast,
        language_runners=language_runners,
        context_factory=context_factory,
        source=source,
    )


def _run_tests_on_py_file(
    path: pathlib.Path,
    mode: ExecutionMode | None,
    acc: _SuiteAccumulator,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = False,
) -> None:
    docstrings = find_docstrings_in_py_file(path)
    if not docstrings:
        return

    extracted: list[tuple[str, list[ExecutableBlock]]] = []
    for name, _lineno, docstring in docstrings:
        tests = extract_docstring_tests(docstring, mode=mode)
        if tests:
            extracted.append((name, tests))

    if not extracted:
        return

    try:
        module = load_module_from_path(path)
    except Exception as e:
        raise RuntimeError(f"Error executing module {path}: {e}") from e

    source_str = str(path)
    for name, tests in extracted:
        _run_extracted_docstring_blocks(
            label=f"[{path}:{name}]",
            tests=tests,
            module_dict=module.__dict__,
            acc=acc,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
            source=source_str,
        )


def _run_tests_on_module(
    mod: types.ModuleType,
    mode: ExecutionMode | None,
    acc: _SuiteAccumulator,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = False,
) -> None:
    source_str = getattr(mod, "__file__", None)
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
            source=source_str,
        )
