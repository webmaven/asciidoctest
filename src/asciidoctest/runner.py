import contextlib
import doctest
import traceback
import typing
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any

from asciidoctrine import AsciiDocError

from asciidoctest.core import (
    LANGUAGE_RUNNERS,
    ExecutableBlock,
    LanguageRunner,
    TestFailureDetail,
    TestSuiteResult,
    register_language_runner,
)
from asciidoctest.parser import (
    block_get_shared_context,
    block_has_reset_marker,
    block_has_shared_marker,
    block_has_test_marker,
)


class AsciiDocTestFailure(AsciiDocError, AssertionError):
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


class PythonRunner:
    def _run_blocks_with_counts(
        self,
        blocks: Sequence[ExecutableBlock],
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
        *,
        _shared_globals: dict[str, Any] | None = None,
        fail_fast: bool = False,
    ) -> tuple[int, int, list[TestFailureDetail]]:
        failures: list[TestFailureDetail] = []
        passed_count = 0
        failed_count = 0
        optionflags = doctest.ELLIPSIS | doctest.IGNORE_EXCEPTION_DETAIL

        @contextlib.contextmanager
        def null_context(block: ExecutableBlock) -> typing.Iterator[dict[str, Any]]:
            yield {}

        ctx_factory = context_factory or null_context

        named_contexts: dict[str, dict[str, Any]] = {}
        current_section_id: int | None = None
        initial_globals: dict[str, Any] = (
            _shared_globals.copy() if _shared_globals is not None else {}
        )
        default_shared: dict[str, Any] = (
            _shared_globals if _shared_globals is not None else {}
        )

        for block in blocks:
            block_failures: list[TestFailureDetail] = []
            with ctx_factory(block) as test_env:
                block_section_id = block.section_id
                if (
                    current_section_id is not None
                    and block_section_id != current_section_id
                ):
                    default_shared.clear()
                    default_shared.update(initial_globals)
                    named_contexts.clear()
                current_section_id = block_section_id

                has_reset = block_has_reset_marker(block)
                if has_reset:
                    default_shared.clear()
                    default_shared.update(initial_globals)
                    named_contexts.clear()

                has_test = block_has_test_marker(block)
                has_shared = block_has_shared_marker(block)
                context_name = block_get_shared_context(block)

                if context_name:
                    if context_name not in named_contexts:
                        named_contexts[context_name] = initial_globals.copy()
                    target_shared = named_contexts[context_name]
                else:
                    target_shared = default_shared

                if has_shared and has_test:
                    should_write_back = False
                    test_globals = target_shared.copy()
                elif has_shared:
                    should_write_back = True
                    test_globals = target_shared
                else:
                    should_write_back = False
                    test_globals = initial_globals.copy()

                if test_env:
                    test_globals.update(test_env)

                if block.is_interactive:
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
                    raise AsciiDocTestFailure(first.message, detail=first)
                failed_count += 1
                failures.extend(block_failures)
            else:
                passed_count += 1

        return passed_count, failed_count, failures

    def run(
        self,
        blocks: list[ExecutableBlock],
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
        *,
        _shared_globals: dict[str, Any] | None = None,
    ) -> list[TestFailureDetail]:
        _, _, failures = self._run_blocks_with_counts(
            blocks,
            context_factory=context_factory,
            _shared_globals=_shared_globals,
            fail_fast=False,
        )
        return failures


register_language_runner("python", PythonRunner())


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
    shared_globals = globs if globs is not None else {}
    runners = language_runners if language_runners is not None else LANGUAGE_RUNNERS

    @contextlib.contextmanager
    def wrapped_ctx(block: ExecutableBlock) -> typing.Iterator[dict[str, Any]]:
        if context_factory:
            with context_factory(block) as extra:
                yield {**shared_globals, **extra}
        else:
            yield dict(shared_globals)

    by_lang: dict[str, list[ExecutableBlock]] = defaultdict(list)
    for b in blocks:
        by_lang[b.language].append(b)

    total_passed = 0
    total_failed = 0
    all_failures: list[TestFailureDetail] = []

    for lang, lang_blocks in by_lang.items():
        runner = runners.get(lang)
        if runner is None:
            continue
        if isinstance(runner, PythonRunner):
            passed, failed, failures = runner._run_blocks_with_counts(
                lang_blocks,
                context_factory=context_factory,
                _shared_globals=shared_globals,
                fail_fast=fail_fast,
            )
            total_passed += passed
            total_failed += failed
            all_failures.extend(failures)
        else:
            failures = runner.run(lang_blocks, context_factory=wrapped_ctx)
            if failures:
                if fail_fast:
                    first = failures[0]
                    raise AsciiDocTestFailure(first.message, detail=first)
                lang_failed = min(len(lang_blocks), len(failures))
                total_failed += lang_failed
                total_passed += len(lang_blocks) - lang_failed
                all_failures.extend(failures)
            else:
                total_passed += len(lang_blocks)

    return TestSuiteResult(
        total=total_passed + total_failed,
        passed=total_passed,
        failed=total_failed,
        failures=tuple(all_failures),
    )
