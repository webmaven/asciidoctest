import textwrap

import pytest

import asciidoctest
from asciidoctest.core import ExecutableBlock
from asciidoctest.parser import extract_blocks
from asciidoctest.runner import AsciiDocTestFailure, run_blocks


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
    with pytest.raises(AsciiDocTestFailure) as exc_info:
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
    with pytest.raises(AsciiDocTestFailure) as exc_info:
        run_blocks(blocks, globs={}, fail_fast=True)
    assert "AssertionError" in str(exc_info.value)
    assert "line 5" in str(exc_info.value)


def test_parse_invalid_asciidoc_error():
    from unittest.mock import patch

    with patch(
        "asciidoctest.parser.parse_ast", side_effect=Exception("Lark Exception")
    ):
        with pytest.raises(Exception) as exc_info:
            extract_blocks("[source,python,test]\n----\nx = 1\n----\n", mode="explicit")
    assert "Lark Exception" in str(exc_info.value)


def test_interactive_unexpected_exception():
    blocks = [
        MockBlock(">>> 1 / 0\n", is_interactive=True, attributes={"test": "true"})
    ]
    with pytest.raises(AsciiDocTestFailure) as exc_info:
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
    with pytest.raises(AsciiDocTestFailure) as exc_info:
        run_blocks(blocks, globs={}, fail_fast=True)
    assert "Exception raised in non-interactive block:" in str(exc_info.value)
    assert "TypeError: custom error" in str(exc_info.value)


def test_extract_docstring_tests_unparseable_graceful():
    from unittest.mock import patch

    from asciidoctest.parser import extract_docstring_tests

    with patch("asciidocstring.parse", side_effect=Exception("unparseable")):
        blocks = extract_docstring_tests("some invalid docstring content")
        assert blocks == []


def test_package_exports():
    import asciidoctest

    assert hasattr(asciidoctest, "__version__")
    assert hasattr(asciidoctest, "AsciiDocTestFailure")
    assert hasattr(asciidoctest, "DocFileSuite")
    assert hasattr(asciidoctest, "DocTestSuite")
    assert hasattr(asciidoctest, "run_docstrings")
    assert not hasattr(asciidoctest, "test_docstrings")
    assert set(asciidoctest.__all__) == {
        "__version__",
        "AsciiDocTestFailure",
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
        LANGUAGE_RUNNERS,
        LanguageRunner,
        TestSuiteResult,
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
        assert "sql" in LANGUAGE_RUNNERS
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
        LANGUAGE_RUNNERS.pop("sql", None)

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
