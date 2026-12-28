import contextlib
import doctest
import itertools
import os
import pathlib
import traceback
import types
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

from asciidoctest.core import (
    INTERACTIVE_PROMPT_REGEX,
    ExecutableBlock,
    ExecutionMode,
    LanguageRunner,
    TestFailureDetail,
    TestSuiteResult,
    get_language_runners,
    register_language_runner,
)
from asciidoctest.module_loader import (
    iter_module_docstrings,
    load_module_from_path,
    resolve_module,
)
from asciidoctest.parser import (
    block_get_shared_context,
    block_has_reset_marker,
    block_has_shared_marker,
    block_has_test_marker,
    extract_blocks,
    extract_blocks_file,
    extract_docstring_tests,
    find_docstrings_in_py_file,
)

__all__ = [
    "AsciiDoctestError",
    "AsciiDoctestFailure",
    "CustomDocTestRunner",
    "PythonRunner",
    "run_adoc",
    "run_adoc_file",
    "run_blocks",
    "run_docstrings",
]


class AsciiDoctestError(Exception):
    """Base exception for asciidoctest runtime and execution errors."""


class AsciiDoctestFailure(AsciiDoctestError, AssertionError):
    """Exception raised when an asciidoc test block execution fails."""

    def __init__(self, message: str, detail: TestFailureDetail | None = None) -> None:
        super().__init__(message)
        self.detail = detail


class CustomDocTestRunner(doctest.DocTestRunner):
    """A customized doctest runner that gathers failures in-memory."""

    def __init__(
        self,
        checker: doctest.OutputChecker | None = None,
        verbose: bool | None = None,
        optionflags: int = 0,
    ) -> None:
        super().__init__(checker=checker, verbose=verbose, optionflags=optionflags)
        self.test_failures: list[dict[str, Any]] = []

    def report_failure(
        self,
        out: Callable[[str], Any] | Any,
        test: doctest.DocTest,
        example: doctest.Example,
        got: str,
    ) -> None:
        msg = (
            f"Failed example:\n    {example.source.strip()}\n"
            f"Expected:\n    {example.want.strip()}\n"
            f"Got:\n    {got.strip()}"
        )
        self.test_failures.append(
            {
                "want": example.want,
                "got": got,
                "lineno": (test.lineno or 0) + example.lineno,
                "example": example,
                "msg": msg,
            }
        )

    def report_unexpected_exception(
        self,
        out: Callable[[str], Any] | Any,
        test: doctest.DocTest,
        example: doctest.Example,
        exc_info: Any,
    ) -> None:
        tb_str = "".join(traceback.format_exception(*exc_info))
        msg = (
            f"Failed example:\n    {example.source.strip()}\n"
            f"Unexpected Exception:\n{tb_str}"
        )
        self.test_failures.append(
            {
                "want": example.want,
                "got": str(exc_info[1]),
                "lineno": (test.lineno or 0) + example.lineno,
                "example": example,
                "msg": msg,
            }
        )


@contextlib.contextmanager
def _null_context(block: ExecutableBlock) -> Iterator[dict[str, Any]]:
    yield {}


class _PythonSession:
    """Per-run execution state preserving ``[shared]`` contexts across interleaved blocks."""

    def __init__(self, globs: Mapping[str, Any] | None = None) -> None:
        self.initial_globals: dict[str, Any] = dict(globs) if globs is not None else {}
        self.default_shared: dict[str, Any] = dict(self.initial_globals)
        self.named_contexts: dict[str, dict[str, Any]] = {}
        self.current_section_id: int | None = None

    def run_blocks(
        self,
        blocks: Sequence[ExecutableBlock],
        *,
        fail_fast: bool = False,
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
    ) -> TestSuiteResult:
        failures: list[TestFailureDetail] = []
        passed_count = 0
        failed_count = 0
        optionflags = doctest.ELLIPSIS | doctest.IGNORE_EXCEPTION_DETAIL
        ctx_factory = context_factory or _null_context

        for block in blocks:
            block_failures: list[TestFailureDetail] = []
            with ctx_factory(block) as test_env:
                block_section_id = block.section_id
                if (
                    self.current_section_id is not None
                    and block_section_id != self.current_section_id
                ):
                    self.default_shared.clear()
                    self.default_shared.update(self.initial_globals)
                    self.named_contexts.clear()
                self.current_section_id = block_section_id

                has_reset = block_has_reset_marker(block)
                if has_reset:
                    self.default_shared.clear()
                    self.default_shared.update(self.initial_globals)
                    self.named_contexts.clear()

                has_test = block_has_test_marker(block)
                has_shared = block_has_shared_marker(block)
                context_name = block_get_shared_context(block)

                if context_name:
                    if context_name not in self.named_contexts:
                        self.named_contexts[context_name] = self.initial_globals.copy()
                    target_shared = self.named_contexts[context_name]
                else:
                    target_shared = self.default_shared

                if has_shared and has_test:
                    should_write_back = False
                    test_globals = target_shared.copy()
                elif has_shared:
                    should_write_back = True
                    test_globals = target_shared
                else:
                    should_write_back = False
                    test_globals = self.initial_globals.copy()

                if test_env:
                    test_globals.update(test_env)

                if block.is_interactive and INTERACTIVE_PROMPT_REGEX.search(block.code):
                    parser = doctest.DocTestParser()
                    test = parser.get_doctest(
                        block.code,
                        test_globals,
                        name=f"block_at_line_{block.line}",
                        filename="<string>",
                        lineno=block.line,
                    )
                    runner = CustomDocTestRunner(optionflags=optionflags)
                    runner.run(test, clear_globs=False)

                    if should_write_back:
                        target_shared.update(test.globs)

                    if runner.test_failures:
                        for failure in runner.test_failures:
                            block_failures.append(
                                TestFailureDetail(
                                    lineno=failure["lineno"],
                                    got=failure["got"],
                                    want=failure["want"],
                                    name=f"block_at_line_{block.line}",
                                    message=f"Test block failure at line {block.line}:\n{failure['msg']}",
                                )
                            )
                else:
                    try:
                        code_content = block.code
                        if not code_content.endswith("\n"):
                            code_content += "\n"
                        padded_code = "\n" * (max(block.line, 1) - 1) + code_content
                        compiled_code = compile(
                            padded_code, f"<block_at_line_{block.line}>", "exec"
                        )
                        exec(compiled_code, test_globals)
                        if should_write_back:
                            target_shared.update(test_globals)
                    except AssertionError:
                        tb = traceback.format_exc()
                        block_failures.append(
                            TestFailureDetail(
                                lineno=block.line,
                                got="",
                                want="",
                                name=f"block_at_line_{block.line}",
                                message=f"Test block failure at line {block.line}:\nAssertion failed in non-interactive block:\n{tb}",
                            )
                        )
                    except Exception as exc:
                        tb = traceback.format_exc()
                        block_failures.append(
                            TestFailureDetail(
                                lineno=block.line,
                                got=str(exc),
                                want="",
                                name=f"block_at_line_{block.line}",
                                message=f"Test block failure at line {block.line}:\nException raised in non-interactive block:\n{tb}",
                            )
                        )

            if block_failures:
                if fail_fast:
                    first = block_failures[0]
                    raise AsciiDoctestFailure(first.message, detail=first)
                failed_count += 1
                failures.extend(block_failures)
            else:
                passed_count += 1

        return TestSuiteResult(
            total=passed_count + failed_count,
            passed=passed_count,
            failed=failed_count,
            failures=tuple(failures),
        )


class PythonRunner:
    """Default :class:`LanguageRunner` for Python interactive and script blocks."""

    def open_session(self, globs: Mapping[str, Any] | None = None) -> _PythonSession:
        return _PythonSession(globs)

    def run(
        self,
        blocks: Sequence[ExecutableBlock],
        *,
        globs: dict[str, Any] | None = None,
        fail_fast: bool = False,
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
    ) -> TestSuiteResult:
        return self.open_session(globs).run_blocks(
            blocks,
            fail_fast=fail_fast,
            context_factory=context_factory,
        )


register_language_runner("python", PythonRunner())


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


def run_blocks(
    blocks: Sequence[ExecutableBlock],
    *,
    globs: dict[str, Any] | None = None,
    fail_fast: bool = False,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """Execute *blocks* using registered or custom language runners."""
    shared_globals = dict(globs) if globs is not None else {}
    runners = get_language_runners(language_runners)
    eligible = [b for b in blocks if b.language.strip().lower() in runners]

    acc = _SuiteAccumulator()
    sessions: dict[str, Any] = {}
    lang_globs: dict[str, dict[str, Any]] = {}
    for lang, group in itertools.groupby(
        eligible, key=lambda b: b.language.strip().lower()
    ):
        runner = runners[lang]
        lang_blocks = list(group)
        open_session = getattr(runner, "open_session", None)
        if callable(open_session):
            session = sessions.get(lang)
            if session is None:
                session = open_session(dict(shared_globals))
                sessions[lang] = session
            result = session.run_blocks(
                lang_blocks,
                fail_fast=fail_fast,
                context_factory=context_factory,
            )
        else:
            runner_globs = lang_globs.setdefault(lang, dict(shared_globals))
            result = runner.run(
                lang_blocks,
                globs=runner_globs,
                fail_fast=fail_fast,
                context_factory=context_factory,
            )
        if fail_fast and result.failures:
            first = result.failures[0]
            raise AsciiDoctestFailure(first.message, detail=first)
        acc.add_result(result)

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
    except AsciiDoctestFailure as e:
        raise AsciiDoctestFailure(f"{label} {e}", detail=e.detail) from None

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


def _record_docstring_parse_failure(
    *,
    label: str,
    lineno: int,
    exc: Exception,
    acc: _SuiteAccumulator,
    fail_fast: bool,
    source: str | None = None,
) -> None:
    msg = f"{label} {exc}"
    detail = TestFailureDetail(
        lineno=lineno,
        got=str(exc),
        want="",
        name=label,
        message=msg,
        source=source,
    )
    if fail_fast:
        raise AsciiDoctestFailure(msg, detail=detail) from exc
    acc.total += 1
    acc.failed += 1
    acc.failures.append(detail)


def _run_tests_on_py_file(
    path: pathlib.Path,
    mode: ExecutionMode | None,
    acc: _SuiteAccumulator,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    fail_fast: bool = False,
    strict: bool = True,
) -> None:
    from asciidoctrine import AsciiDocError

    docstrings = find_docstrings_in_py_file(path)
    if not docstrings:
        return

    module: types.ModuleType | None = None
    source_str = str(path)
    for name, lineno, docstring in docstrings:
        label = f"[{path}:{name}]"
        try:
            tests = extract_docstring_tests(docstring, mode=mode, strict=strict)
        except AsciiDocError as exc:
            _record_docstring_parse_failure(
                label=label,
                lineno=lineno,
                exc=exc,
                acc=acc,
                fail_fast=fail_fast,
                source=source_str,
            )
            continue
        if not tests:
            continue
        if module is None:
            try:
                module = load_module_from_path(path)
            except Exception as e:
                raise RuntimeError(f"Error executing module {path}: {e}") from e
        _run_extracted_docstring_blocks(
            label=label,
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
    strict: bool = True,
) -> None:
    from asciidoctrine import AsciiDocError

    source_str = getattr(mod, "__file__", None)
    for name, docstring in iter_module_docstrings(mod):
        label = f"[{name}]"
        try:
            tests = extract_docstring_tests(docstring, mode=mode, strict=strict)
        except AsciiDocError as exc:
            _record_docstring_parse_failure(
                label=label,
                lineno=1,
                exc=exc,
                acc=acc,
                fail_fast=fail_fast,
                source=source_str,
            )
            continue
        if not tests:
            continue
        _run_extracted_docstring_blocks(
            label=label,
            tests=tests,
            module_dict=mod.__dict__,
            acc=acc,
            fail_fast=fail_fast,
            language_runners=language_runners,
            context_factory=context_factory,
            source=source_str,
        )


def run_docstrings(
    target: str | os.PathLike[str] | types.ModuleType,
    *,
    mode: ExecutionMode | None = "explicit",
    fail_fast: bool = False,
    strict: bool = True,
    language_runners: Mapping[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
) -> TestSuiteResult:
    """Extract and execute AsciiDoc doctests from Python files, dirs, or modules."""
    acc = _SuiteAccumulator()

    if isinstance(target, types.ModuleType):
        _run_tests_on_module(
            target,
            mode=mode,
            acc=acc,
            fail_fast=fail_fast,
            strict=strict,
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
            strict=strict,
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
                strict=strict,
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
                    strict=strict,
                    language_runners=language_runners,
                    context_factory=context_factory,
                )
        else:
            raise ValueError(f"Invalid source path or module: {target}")
    else:
        raise ValueError(f"Invalid source path or module: {target}")

    return acc.to_result()
