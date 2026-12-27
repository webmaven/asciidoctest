import contextlib
import doctest
import traceback
import typing
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from asciidoctest.core import (
    LANGUAGE_RUNNERS,
    ExecutableBlock,
    LanguageRunner,
    TestFailureDetail,
    register_language_runner,
)
from asciidoctest.parser import (
    block_get_shared_context,
    block_has_reset_marker,
    block_has_shared_marker,
    block_has_test_marker,
)


class AsciiDocTestFailure(AssertionError):
    """Exception raised when an asciidoc test block execution fails."""

    def __init__(self, message: str, detail: TestFailureDetail | None = None) -> None:
        super().__init__(message)
        self.detail = detail
        self.source: str | None = None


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


class _DocumentState:
    """Keep Python namespaces across separately reported blocks of one document."""

    def __init__(self, initial: dict[str, Any]) -> None:
        self.initial = initial.copy()
        self.named: dict[str, dict[str, Any]] = {}
        self.section: str | None = None


class PythonRunner:
    def run(
        self,
        blocks: list[ExecutableBlock],
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
        *,
        _shared_globals: dict[str, Any] | None = None,
        _document: _DocumentState | None = None,
    ) -> list[TestFailureDetail]:
        failures: list[TestFailureDetail] = []
        optionflags = doctest.ELLIPSIS | doctest.IGNORE_EXCEPTION_DETAIL

        @contextlib.contextmanager
        def null_context(block: ExecutableBlock) -> typing.Iterator[dict[str, Any]]:
            yield {}

        ctx_factory = context_factory or null_context

        default_shared: dict[str, Any] = (
            _shared_globals if _shared_globals is not None else {}
        )
        document = _document or _DocumentState(default_shared)
        initial_globals = document.initial
        named_contexts = document.named

        for block in blocks:
            with ctx_factory(block) as test_env:
                block_section_id = block.attributes.get("__section_id__")
                if (
                    block_section_id is not None
                    and document.section is not None
                    and block_section_id != document.section
                ):
                    default_shared.clear()
                    default_shared.update(initial_globals)
                    named_contexts.clear()
                if block_section_id is not None:
                    document.section = block_section_id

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
                            failures.append(
                                {
                                    "lineno": failure["lineno"],
                                    "got": failure["got"],
                                    "want": failure["want"],
                                    "name": f"block_at_line_{block.line}",
                                    "message": f"Test block failure at line {block.line}:\n{failure['msg']}",
                                }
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
                        failures.append(
                            {
                                "lineno": block.line,
                                "got": "",
                                "want": "",
                                "name": f"block_at_line_{block.line}",
                                "message": f"Test block failure at line {block.line}:\nAssertion failed in non-interactive block:\n{tb}",
                            }
                        )
                    except Exception as exc:
                        tb = traceback.format_exc()
                        failures.append(
                            {
                                "lineno": block.line,
                                "got": str(exc),
                                "want": "",
                                "name": f"block_at_line_{block.line}",
                                "message": f"Test block failure at line {block.line}:\nException raised in non-interactive block:\n{tb}",
                            }
                        )

        return failures


register_language_runner("python", PythonRunner())


def run_test_blocks(
    blocks: list[Any],
    shared_globals: dict[str, Any] | None = None,
    language_runners: dict[str, LanguageRunner] | None = None,
    context_factory: Callable[[ExecutableBlock], AbstractContextManager[dict[str, Any]]]
    | None = None,
    *,
    _document: _DocumentState | None = None,
) -> None:
    if shared_globals is None:
        shared_globals = {}

    runners = language_runners if language_runners is not None else LANGUAGE_RUNNERS

    @contextlib.contextmanager
    def wrapped_ctx(block: ExecutableBlock) -> typing.Iterator[dict[str, Any]]:
        if context_factory:
            with context_factory(block) as extra:
                yield {**shared_globals, **extra}
        else:
            yield dict(shared_globals)

    from collections import defaultdict

    by_lang = defaultdict(list)
    for b in blocks:
        by_lang[b.language].append(b)

    for lang, lang_blocks in by_lang.items():
        runner = runners.get(lang)
        if runner:
            if isinstance(runner, PythonRunner):
                failures = runner.run(
                    lang_blocks,
                    context_factory=context_factory,
                    _shared_globals=shared_globals,
                    _document=_document,
                )
            else:
                failures = runner.run(lang_blocks, context_factory=wrapped_ctx)
            if failures:
                # Raise on first failure just like before
                first = failures[0]
                raise AsciiDocTestFailure(first["message"], detail=first)
