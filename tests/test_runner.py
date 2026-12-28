import textwrap

import pytest

import asciidoctest
from asciidoctest.core import ExecutableBlock
from asciidoctest.parser import extract_blocks
from asciidoctest.runner import AsciiDoctestFailure, run_blocks


def MockBlock(content, is_interactive=False, line_number=1, attributes=None):
    attrs = attributes or {}
    return ExecutableBlock(
        language="python",
        code=content,
        line=line_number,
        is_interactive=is_interactive,
        attributes=attrs,
    )


# 1. Test Parsing/Extraction Modes & Eager Mode Bypass
def test_parse_explicit_mode():
    content = textwrap.dedent("""\
        = Sample Document
        
        This block should be skipped:
        [source,python]
        ----
        x = 1
        ----
        
        This block should be run:
        [source,python,test]
        ----
        y = 2
        ----
        
        This block should also be run:
        [source,python,shared]
        ----
        z = 3
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 2
    assert "y = 2" in blocks[0].code
    assert "z = 3" in blocks[1].code


def test_parse_explicit_mode_no_markers_returns_empty():
    content = textwrap.dedent("""\
        [source,python]
        ----
        x = 1
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert blocks == []


def test_parse_eager_mode_active():
    content = textwrap.dedent("""\
        = Sample Document
        
        This block has no test marker:
        [source,python]
        ----
        x = 1
        ----
        
        This block also has no test marker:
        [source,python]
        ----
        y = 2
        ----
        """)
    # Since there are NO explicit markers anywhere, eager mode extracts all blocks
    blocks = extract_blocks(content, mode="eager")
    assert len(blocks) == 2
    assert "x = 1" in blocks[0].code
    assert "y = 2" in blocks[1].code


def test_parse_eager_mode_disabled_by_explicit_markers():
    content = textwrap.dedent("""\
        = Sample Document
        
        This block has no test marker and should be skipped because there is an explicit block elsewhere:
        [source,python]
        ----
        x = 1
        ----
        
        This block has an explicit test marker:
        [source,python,test]
        ----
        y = 2
        ----
        """)
    # Since there is an explicit marker ("test"), eager mode falls back to explicit and skips the first block
    blocks = extract_blocks(content, mode="eager")
    assert len(blocks) == 1
    assert "y = 2" in blocks[0].code


# 2. Test execution of the four semantic cases: Case A, B, C/D
def test_case_c_test_only_is_isolated_and_ephemeral():
    # 'test' blocks run in complete isolation ({})
    blocks = [
        MockBlock("a = 100", is_interactive=False, attributes={"test": "true"}),
        # Since the first block ran in complete isolation, 'a' is not defined here
        MockBlock(
            "assert 'a' not in globals()",
            is_interactive=False,
            attributes={"test": "true"},
        ),
    ]
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)
    assert shared_globals == {}


def test_case_b_shared_only_is_read_write_and_persistent():
    # 'shared' blocks run in persistent, read-write shared globals without mutating caller globs
    blocks = [
        MockBlock("a = 200", is_interactive=False, attributes={"shared": "true"}),
        MockBlock("b = a + 50", is_interactive=False, attributes={"shared": "true"}),
        MockBlock(">>> b\n250\n", is_interactive=True, attributes={"shared": "true"}),
        MockBlock(
            "assert a == 200 and b == 250 and INIT == 1",
            is_interactive=False,
            attributes={"shared": "true"},
        ),
    ]
    shared_globals = {"INIT": 1}
    result = run_blocks(blocks, globs=shared_globals, fail_fast=True)
    assert result.passed == 4
    assert shared_globals == {"INIT": 1}


def test_case_a_shared_and_test_is_ephemeral_copy():
    # 'shared, test' blocks get an ephemeral copy of the state which is discarded afterwards
    blocks = [
        # Setup preceding state
        MockBlock("a = 500", is_interactive=False, attributes={"shared": "true"}),
        # This block reads 'a' but its mutations are discarded
        MockBlock(
            "assert a == 500\nb = a + 100\n",
            is_interactive=False,
            attributes={"shared": "true", "test": "true"},
        ),
        # Confirm that 'b' was NOT written back to shared namespace
        MockBlock(
            "assert a == 500 and 'b' not in globals()",
            is_interactive=False,
            attributes={"shared": "true"},
        ),
    ]
    shared_globals = {}
    result = run_blocks(blocks, globs=shared_globals, fail_fast=True)
    assert result.passed == 3
    assert shared_globals == {}


def test_interactive_failure_reporting():
    blocks = [
        MockBlock(
            ">>> 1 + 1\n5\n",
            is_interactive=True,
            line_number=10,
            attributes={"test": "true"},
        )
    ]
    with pytest.raises(AsciiDoctestFailure) as exc_info:
        run_blocks(blocks, globs={}, fail_fast=True)
    assert "Expected: 5" in str(exc_info.value) or "Expected:\n    5" in str(
        exc_info.value
    )
    assert "line 10" in str(exc_info.value)


def test_non_interactive_failure_reporting():
    blocks = [
        MockBlock(
            "x = 10\nassert x == 20\n",
            is_interactive=False,
            line_number=5,
            attributes={"test": "true"},
        )
    ]
    with pytest.raises(AsciiDoctestFailure) as exc_info:
        run_blocks(blocks, globs={}, fail_fast=True)
    assert "AssertionError" in str(exc_info.value)
    assert "line 5" in str(exc_info.value)


def test_parse_invalid_asciidoc_error():
    from unittest.mock import patch

    with patch("asciidoctrine.parse_ast", side_effect=Exception("Lark Exception")):
        with pytest.raises(Exception) as exc_info:
            extract_blocks("[source,python,test]\n----\nx = 1\n----\n", mode="explicit")
    assert "Lark Exception" in str(exc_info.value)


def test_interactive_unexpected_exception():
    blocks = [
        MockBlock(">>> 1 / 0\n", is_interactive=True, attributes={"test": "true"})
    ]
    with pytest.raises(AsciiDoctestFailure) as exc_info:
        run_blocks(blocks, globs={}, fail_fast=True)
    assert "Unexpected Exception" in str(exc_info.value)
    assert "ZeroDivisionError" in str(exc_info.value)


def test_non_interactive_generic_exception():
    blocks = [
        MockBlock(
            "raise TypeError('custom error')",
            is_interactive=False,
            line_number=10,
            attributes={"test": "true"},
        )
    ]
    with pytest.raises(AsciiDoctestFailure) as exc_info:
        run_blocks(blocks, globs={}, fail_fast=True)
    assert "Exception raised in non-interactive block:" in str(exc_info.value)
    assert "TypeError: custom error" in str(exc_info.value)


def test_extract_docstring_tests_plain_prose_fast_check_skips_parse():
    """Plain prose without code markers short-circuits before calling asciidocstring.parse."""
    from unittest.mock import patch

    from asciidoctest.parser import extract_docstring_tests

    with patch(
        "asciidocstring.parse", side_effect=AssertionError("should not be called")
    ):
        blocks = extract_docstring_tests("some plain prose docstring content")
        assert blocks == []


def test_extract_docstring_tests_strict_default_failure_reporting_and_salvage(tmp_path):
    """strict=True (default) fails closed; runners record AsciiDocError as test failures; strict=False salvages blocks."""
    import types

    import pytest
    from asciidocstring import AsciiDocstringWarning
    from asciidoctrine import AsciiDocError

    from asciidoctest import AsciiDoctestFailure, run_docstrings
    from asciidoctest.parser import extract_docstring_tests

    bad_prose_with_valid_test = (
        "Summary line.\n\n"
        "[source,python,test]\n"
        "----\n"
        "assert 1 + 1 == 2\n"
        "----\n\n"
        "Unclosed block below:\n\n"
        "====\n"
        "missing close\n"
    )

    # 1. Default strict=True raises AsciiDocError directly from extract_docstring_tests
    with pytest.raises(AsciiDocError, match="Unclosed block delimiter"):
        extract_docstring_tests(bad_prose_with_valid_test)

    # 2. Explicit strict=False emits AsciiDocstringWarning and salvages valid sibling [source,python,test] block
    with pytest.warns(AsciiDocstringWarning, match="Unclosed block delimiter"):
        blocks = extract_docstring_tests(bad_prose_with_valid_test, strict=False)
    assert len(blocks) == 1
    assert "assert 1 + 1 == 2" in blocks[0].code

    # 2b. Unrecoverable grammar error raises under default strict=True and degrades to [] under strict=False
    hard_grammar_err = "[source,python\n----\nassert 1 == 1\n----\n"
    with pytest.raises(AsciiDocError):
        extract_docstring_tests(hard_grammar_err)
    with pytest.warns(AsciiDocstringWarning):
        assert extract_docstring_tests(hard_grammar_err, strict=False) == []

    # 3. 3-dash typo closing a 4-dash [source,python,test] block fails loudly under default run_docstrings()
    py_file = tmp_path / "broken_and_valid.py"
    py_file.write_text(
        "def broken():\n"
        '    """Add numbers.\n\n'
        "    [source,python,test]\n"
        "    ----\n"
        "    assert 2 + 2 == 5\n"
        "    ---\n"
        '    """\n\n'
        "def valid():\n"
        '    """Valid docstring.\n\n'
        "    [source,python,test]\n"
        "    ----\n"
        "    assert 3 + 3 == 6\n"
        "    ----\n"
        '    """\n',
        encoding="utf-8",
    )

    # fail_fast=False records broken() as 1 failed and still runs valid() as 1 passed
    res = run_docstrings(py_file, mode="explicit", fail_fast=False)
    assert not res.ok
    assert res.total == 2
    assert res.passed == 1
    assert res.failed == 1
    assert len(res.failures) == 1
    assert "broken" in res.failures[0].name
    assert "Unclosed verbatim block" in res.failures[0].message

    # fail_fast=True raises AsciiDoctestFailure immediately on broken()
    with pytest.raises(AsciiDoctestFailure, match="Unclosed verbatim block"):
        run_docstrings(py_file, mode="explicit", fail_fast=True)

    # Module target also records parse failure cleanly
    mod = types.ModuleType("dyn_broken_mod")
    mod.__doc__ = bad_prose_with_valid_test
    mod_res = run_docstrings(mod, fail_fast=False)
    assert not mod_res.ok and mod_res.failed == 1
    with pytest.warns(AsciiDocstringWarning):
        mod_salvaged = run_docstrings(mod, strict=False)
    assert mod_salvaged.ok and mod_salvaged.passed == 1


def test_package_exports():
    import asciidoctest

    assert hasattr(asciidoctest, "__version__")
    assert hasattr(asciidoctest, "AsciiDoctestError")
    assert hasattr(asciidoctest, "AsciiDoctestFailure")
    assert hasattr(asciidoctest, "DocFileSuite")
    assert hasattr(asciidoctest, "DocTestSuite")
    assert hasattr(asciidoctest, "run_docstrings")
    assert not hasattr(asciidoctest, "test_docstrings")
    assert set(asciidoctest.__all__) == {
        "__version__",
        "AsciiDoctestError",
        "AsciiDoctestFailure",
        "DocFileSuite",
        "DocTestSuite",
        "ExecutableBlock",
        "ExecutionMode",
        "LanguageRunner",
        "TestFailureDetail",
        "TestSuiteResult",
        "extract_blocks",
        "extract_blocks_file",
        "register_language_runner",
        "run_adoc",
        "run_adoc_file",
        "run_blocks",
        "run_docstrings",
    }


def test_traceback_line_numbers_are_absolute_doc_lines() -> None:
    """Regression for issue #5: tracebacks must reference real document lines."""
    doc = (
        "= t\n"
        "\n"
        "Some intro text.\n"
        "\n"
        "[source,python,test]\n"
        "----\n"
        "x = 1\n"
        "assert x == 2\n"
        "----\n"
    )
    stats = asciidoctest.run_adoc(doc)
    assert stats.failed == 1
    message = stats.failures[0].message
    # The assert lives on document line 8; the traceback must say so.
    assert "<block_at_line_7>" in message
    assert "line 8, in <module>" in message


def test_traceback_line_numbers_absolute_plain_block() -> None:
    """Same alignment for a plain delimiter block (no attribute line)."""
    doc = "= t\n\n----\nx = 1\nassert x == 2\n----\n"
    stats = asciidoctest.run_adoc(doc, mode="eager")
    assert stats.failed == 1
    message = stats.failures[0].message
    assert "<block_at_line_4>" in message
    assert "line 5, in <module>" in message


def test_assert_false_with_prompt_in_string_not_interactive() -> None:
    """Regression: '>>>' inside string literal must not trigger interactive mode."""
    doc = '= t\n\n[source,python,test]\n----\nassert False, "a >>> b"\n----\n'
    blocks = extract_blocks(doc)
    assert len(blocks) == 1
    assert blocks[0].is_interactive is False

    stats = asciidoctest.run_adoc(doc)
    assert stats.failed == 1
    assert "AssertionError" in stats.failures[0].message

    # Even if is_interactive=True is passed manually, runner falls back to exec
    manual = [
        MockBlock(
            'assert False, "a >>> b"',
            is_interactive=True,
            attributes={"test": "true"},
        )
    ]
    manual_stats = run_blocks(manual)
    assert manual_stats.failed == 1


def test_run_blocks_never_mutates_or_clears_caller_globs() -> None:
    caller_globs = {"KEEP": 42}
    blocks = [
        MockBlock("x = 1", attributes={"shared": "true"}),
        MockBlock("y = 2", attributes={"reset": "true", "shared": "true"}),
    ]
    result = run_blocks(blocks, globs=caller_globs, fail_fast=True)
    assert result.passed == 2
    assert caller_globs == {"KEEP": 42}


def test_executable_block_attributes_are_frozen() -> None:
    from types import MappingProxyType

    raw = {"test": "true"}
    block = ExecutableBlock(
        language="python",
        code="pass",
        line=1,
        attributes=raw,
    )
    raw["mutated"] = "yes"
    assert isinstance(block.attributes, MappingProxyType)
    assert "mutated" not in block.attributes
    with pytest.raises(TypeError):
        block.attributes["new"] = "nope"  # type: ignore[index]

    default_block = ExecutableBlock(language="python", code="pass", line=1)
    assert isinstance(default_block.attributes, MappingProxyType)
    with pytest.raises(TypeError):
        default_block.attributes["new"] = "nope"  # type: ignore[index]


def test_language_runner_protocol_normalization_and_order() -> None:
    import contextlib
    from collections.abc import Iterator, Sequence

    from asciidoctest.core import (
        _LANGUAGE_RUNNERS,
        LanguageRunner,
        TestSuiteResult,
        get_language_runners,
        register_language_runner,
    )
    from asciidoctest.runner import PythonRunner

    assert isinstance(PythonRunner(), LanguageRunner)

    execution_log: list[tuple[str, int]] = []
    ctx_order: list[int] = []

    @contextlib.contextmanager
    def track_ctx(block: ExecutableBlock) -> Iterator[dict[str, object]]:
        ctx_order.append(block.line)
        yield {}

    class RecordingRunner:
        def run(
            self,
            blocks: Sequence[ExecutableBlock],
            *,
            globs=None,
            fail_fast=False,
            context_factory=None,
        ) -> TestSuiteResult:
            for b in blocks:
                if context_factory is not None:
                    with context_factory(b):
                        pass
                execution_log.append((b.language, b.line))
            return TestSuiteResult(
                total=len(blocks), passed=len(blocks), failed=0, failures=()
            )

    rec = RecordingRunner()
    assert isinstance(rec, LanguageRunner)

    # Register with uppercase + whitespace; verify normalized lookup and cleanup
    register_language_runner("  SQL  ", rec)
    try:
        assert "sql" in get_language_runners()
        blocks = [
            MockBlock("x = 1", line_number=1, attributes={"test": "true"}),
            ExecutableBlock(language="SQL", code="SELECT 1", line=2),
            MockBlock("y = 2", line_number=3, attributes={"test": "true"}),
        ]
        res = run_blocks(blocks, context_factory=track_ctx)
        assert res.total == 3
        assert res.passed == 3
        assert execution_log == [("SQL", 2)]
        assert ctx_order == [1, 2, 3]
    finally:
        _LANGUAGE_RUNNERS.pop("sql", None)

    # language_runners override merges over defaults without dropping "python"
    override_log: list[str] = []

    class CustomSqlRunner:
        def run(
            self,
            blocks: Sequence[ExecutableBlock],
            *,
            globs=None,
            fail_fast=False,
            context_factory=None,
        ) -> TestSuiteResult:
            override_log.extend(b.code for b in blocks)
            return TestSuiteResult(
                total=len(blocks), passed=len(blocks), failed=0, failures=()
            )

    mixed_blocks = [
        MockBlock("assert 1 == 1", line_number=1, attributes={"test": "true"}),
        ExecutableBlock(language="sql", code="SELECT 42", line=2),
        MockBlock("assert 2 == 2", line_number=3, attributes={"test": "true"}),
    ]
    res2 = run_blocks(mixed_blocks, language_runners={"SQL": CustomSqlRunner()})
    assert res2.total == 3
    assert res2.passed == 3
    assert override_log == ["SELECT 42"]


def test_extract_blocks_default_mode_explicit_and_none_unfiltered() -> None:
    doc = textwrap.dedent("""\
        [source,python]
        ----
        a = 1
        ----

        [source,python,test]
        ----
        b = 2
        ----
        """)
    assert len(extract_blocks(doc)) == 1
    assert len(extract_blocks(doc, mode=None)) == 2


def test_interleaved_languages_preserve_shared_state_and_document_order() -> None:
    """Interleaved non-Python blocks must preserve Python [shared] state and exact order."""
    from asciidoctest.core import TestSuiteResult
    from asciidoctest.runner import run_adoc

    order: list[str] = []

    class RecordingShellRunner:
        def run(
            self,
            blocks,
            *,
            globs=None,
            fail_fast=False,
            context_factory=None,
        ) -> TestSuiteResult:
            for block in blocks:
                order.append(f"sh:{block.code.strip()}")
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    doc = (
        "== Section One\n\n"
        "[source,python,shared]\n"
        "----\n"
        "x = 41\n"
        "order.append('py:setup')\n"
        "----\n\n"
        "[source,python,shared=named_ctx]\n"
        "----\n"
        "y = 'kept'\n"
        "----\n\n"
        "[source,sh,test]\n"
        "----\n"
        "echo middle\n"
        "----\n\n"
        "[source,python,shared,test]\n"
        "----\n"
        "assert x == 41\n"
        "order.append('py:check')\n"
        "----\n\n"
        "[source,python,shared=named_ctx,test]\n"
        "----\n"
        "assert y == 'kept'\n"
        "----\n\n"
        "== Section Two\n\n"
        "[source,sh,test]\n"
        "----\n"
        "echo sec2\n"
        "----\n\n"
        "[source,python,shared,test]\n"
        "----\n"
        "assert 'x' not in globals()\n"
        "order.append('py:sec2')\n"
        "----\n"
    )
    res = run_adoc(
        doc,
        globs={"order": order},
        mode="explicit",
        language_runners={"sh": RecordingShellRunner()},
    )
    assert res.ok is True
    assert res.total == 7
    assert res.passed == 7
    assert order == [
        "py:setup",
        "sh:echo middle",
        "py:check",
        "sh:echo sec2",
        "py:sec2",
    ]


def test_unmarked_foreign_docstring_examples_skipped_in_explicit_mode() -> None:
    """Google/NumPy Examples without AsciiDoc test markers skip explicit mode, run in eager."""
    from asciidoctest.parser import extract_docstring_tests

    google_doc = "Compute value.\n\nExamples:\n    ```python\n    x = 1 + 1\n    ```\n"
    assert extract_docstring_tests(google_doc, mode="explicit") == []
    eager_blocks = extract_docstring_tests(google_doc, mode="eager")
    assert len(eager_blocks) == 1
    assert eager_blocks[0].markers == ("source", "python")


def test_interleaved_runner_globs_isolation_reset_and_fail_fast() -> None:
    """Verify custom runner globs isolation, [reset] across interleaved runs, and fail_fast."""
    from asciidoctrine import AsciiDocError

    from asciidoctest.core import TestFailureDetail, TestSuiteResult
    from asciidoctest.runner import AsciiDoctestError, run_adoc

    seen_after_failure: list[str] = []

    class MutatingShellRunner:
        def run(
            self,
            blocks,
            *,
            globs=None,
            fail_fast=False,
            context_factory=None,
        ) -> TestSuiteResult:
            assert globs is not None
            for b in blocks:
                if b.code.strip() == "FAIL":
                    detail = TestFailureDetail(
                        lineno=b.line,
                        got="1",
                        want="0",
                        name="sh",
                        message="shell boom",
                    )
                    return TestSuiteResult(
                        total=1, passed=0, failed=1, failures=(detail,)
                    )
                globs["sh_counter"] = globs.get("sh_counter", 0) + 1
                globs["leaked_from_sh"] = True
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    caller_globs: dict[str, object] = {"base": 10}
    doc = (
        "== Section One\n\n"
        "[source,python,shared=ctx_a]\n"
        "----\n"
        "val = base + 1\n"
        "----\n\n"
        "[source,sh,test]\n"
        "----\n"
        "step1\n"
        "----\n\n"
        "[source,python,shared=ctx_a,test]\n"
        "----\n"
        "assert val == 11\n"
        "assert 'leaked_from_sh' not in globals()\n"
        "----\n\n"
        "[source,python,reset,shared=ctx_a,test]\n"
        "----\n"
        "assert 'val' not in globals()\n"
        "----\n\n"
        "== Section Two\n\n"
        "[source,python,shared=ctx_b]\n"
        "----\n"
        "keep_b = 99\n"
        "----\n\n"
        "[source,sh,test]\n"
        "----\n"
        "step2\n"
        "----\n\n"
        "== Section Three\n\n"
        "[source,python,shared=ctx_b,test]\n"
        "----\n"
        "assert 'keep_b' not in globals()\n"
        "----\n"
    )
    res = run_adoc(
        doc,
        globs=caller_globs,
        mode="explicit",
        language_runners={"sh": MutatingShellRunner()},
    )
    assert res.ok is True
    assert res.total == 7
    assert caller_globs == {"base": 10}

    # fail_fast=True aborts before trailing interleaved blocks and is NOT an AsciiDocError
    fail_doc = (
        "[source,sh,test]\n"
        "----\n"
        "FAIL\n"
        "----\n\n"
        "[source,python,test]\n"
        "----\n"
        "seen_after_failure.append('should-not-run')\n"
        "----\n"
    )
    caught_as_parse_error = False
    with pytest.raises(AsciiDoctestFailure, match="shell boom") as exc_info:
        try:
            run_adoc(
                fail_doc,
                globs={"seen_after_failure": seen_after_failure},
                mode="explicit",
                fail_fast=True,
                language_runners={"sh": MutatingShellRunner()},
            )
        except AsciiDocError:
            caught_as_parse_error = True
    assert caught_as_parse_error is False
    assert isinstance(exc_info.value, AsciiDoctestError)
    assert seen_after_failure == []


def test_custom_language_runner_open_session_preserves_state_across_interleaved_blocks():
    """Any LanguageRunner implementing open_session() keeps session state across interleaved languages."""
    from asciidoctest import ExecutableBlock, TestSuiteResult, run_blocks

    events: list[str] = []

    class _CountingSession:
        def __init__(self, initial: int) -> None:
            self.count = initial

        def run_blocks(
            self, blocks, *, fail_fast: bool = False, context_factory=None
        ) -> TestSuiteResult:
            for b in blocks:
                self.count += 1
                events.append(f"{b.code}:{self.count}")
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    class _StatefulCustomRunner:
        def open_session(self, globs=None):
            return _CountingSession(initial=0)

        def run(
            self, blocks, *, globs=None, fail_fast: bool = False, context_factory=None
        ) -> TestSuiteResult:
            return self.open_session(globs).run_blocks(
                blocks, fail_fast=fail_fast, context_factory=context_factory
            )

    class _NoopOtherRunner:
        def run(
            self, blocks, *, globs=None, fail_fast: bool = False, context_factory=None
        ) -> TestSuiteResult:
            for b in blocks:
                events.append(f"other:{b.code}")
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    blocks = [
        ExecutableBlock(language="custom", code="a", line=1),
        ExecutableBlock(language="other", code="mid", line=2),
        ExecutableBlock(language="custom", code="b", line=3),
    ]
    res = run_blocks(
        blocks,
        language_runners={
            "custom": _StatefulCustomRunner(),
            "other": _NoopOtherRunner(),
        },
    )
    assert res.ok
    assert res.passed == 3
    assert events == ["a:1", "other:mid", "b:2"]
