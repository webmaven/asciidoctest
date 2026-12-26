"""Tests for ExecutableBlock models, LanguageRunner dispatch, and extraction."""

from contextlib import contextmanager
from dataclasses import is_dataclass
from pathlib import Path
from typing import Any

import pytest
from asciidoctrine import AsciiDocError

from asciidoctest import (
    AsciiDoctestFailure,
    ExecutableBlock,
    LanguageRunner,
    TestFailureDetail,
    TestSuiteResult,
    extract_blocks,
    extract_blocks_file,
    register_language_runner,
    run_adoc,
    run_blocks,
)
from asciidoctest.core import (
    _LANGUAGE_RUNNERS,
    get_language_runners,
    load_module_from_path,
)
from asciidoctest.parser import extract_docstring_tests
from asciidoctest.runner import PythonRunner


def test_executable_block_is_frozen_dataclass() -> None:
    assert is_dataclass(ExecutableBlock)
    block = ExecutableBlock(language="python", code="print(1)", line=10)
    assert block.section_title == "Document"
    assert block.section_id == 0
    assert block.markers == ()
    assert block.roles == ()
    assert block.attributes == {}
    with pytest.raises(Exception, match=".*"):
        block.code = "print(2)"  # type: ignore[misc]


def test_ascii_doc_test_failure_inherits_error_and_assertion() -> None:
    from asciidoctest import AsciiDoctestError

    assert issubclass(AsciiDoctestFailure, AsciiDoctestError)
    assert issubclass(AsciiDoctestFailure, AssertionError)
    assert not issubclass(AsciiDoctestFailure, AsciiDocError)


def test_extract_blocks_fast_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asciidoctrine

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("parse_ast should not be called when fast_check skips")

    monkeypatch.setattr(asciidoctrine, "parse_ast", boom)
    doc_path = tmp_path / "doc.adoc"
    doc_path.write_text("= Title\n\nNo markers here.", encoding="utf-8")
    blocks = extract_blocks_file(doc_path)
    assert blocks == []


def test_extract_blocks_file_with_markers(tmp_path: Path) -> None:
    doc_path = tmp_path / "doc.adoc"
    doc_path.write_text(
        "= Title\n\n[source,python]\n----\nprint('hello')\n----\n",
        encoding="utf-8",
    )
    blocks = extract_blocks_file(doc_path, mode=None)
    assert len(blocks) == 1
    assert blocks[0].language == "python"
    assert blocks[0].code == "print('hello')"
    assert blocks[0].line == 5


def test_extract_blocks_mode_filtering() -> None:
    doc = "= Title\n\n[source,python]\n----\nx = 1\n----\n"
    assert extract_blocks(doc) == []
    assert len(extract_blocks(doc, mode=None)) == 1
    assert extract_blocks(doc, mode="explicit") == []
    assert len(extract_blocks(doc, mode="eager")) == 1


def test_load_module_from_path_nested(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "my_pkg" / "nested"
    pkg_dir.mkdir(parents=True)
    (tmp_path / "my_pkg" / "__init__.py").touch()
    (pkg_dir / "__init__.py").write_text("my_var = 42", encoding="utf-8")

    mod = load_module_from_path(pkg_dir / "__init__.py")
    assert mod.my_var == 42  # type: ignore[attr-defined]
    assert mod.__name__ == "my_pkg.nested"


def test_test_failure_detail_and_suite_result_dataclasses() -> None:
    assert is_dataclass(TestFailureDetail)
    assert is_dataclass(TestSuiteResult)
    detail = TestFailureDetail(
        name="test",
        message="failed",
        lineno=10,
        want="42",
        got="43",
    )
    assert detail.want == "42"
    assert detail.got == "43"
    assert detail.lineno == 10

    ok_res = TestSuiteResult(total=1, passed=1, failed=0)
    assert ok_res.ok is True
    assert ok_res.failures == ()

    fail_res = TestSuiteResult(total=1, passed=0, failed=1, failures=(detail,))
    assert fail_res.ok is False


class DummyRunner(LanguageRunner):
    def run(self, blocks, *, globs=None, fail_fast=False, context_factory=None):
        return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)


def test_language_runner_protocol() -> None:
    class RecordingRunner:
        def __init__(self) -> None:
            self.seen: list[str] = []

        def run(self, blocks, *, globs=None, fail_fast=False, context_factory=None):
            for b in blocks:
                self.seen.append(b.code)
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    runner = RecordingRunner()
    assert callable(getattr(runner, "run", None))
    register_language_runner("dummy_lang", runner)
    try:
        block = ExecutableBlock(language="dummy_lang", code="echo hi", line=1)
        res = run_blocks([block])
        assert res.ok is True
        assert res.passed == 1
        assert runner.seen == ["echo hi"]
        runners = get_language_runners()
        assert "dummy_lang" in runners
        from types import MappingProxyType

        assert isinstance(runners, MappingProxyType)
        with pytest.raises(TypeError):
            runners["x"] = runner  # type: ignore[index]
    finally:
        _LANGUAGE_RUNNERS.pop("dummy_lang", None)


def test_executable_block_has_marker() -> None:
    block = ExecutableBlock(
        language="python",
        code="print('hi')",
        line=1,
        markers=("foo", "bar", "baz"),
        roles=("bar",),
        attributes={"positional": ["baz"]},
    )
    assert block.has_marker("foo")
    assert block.has_marker("FOO")
    assert not block.has_marker("FOO", case_sensitive=True)
    assert block.has_marker("bar")
    assert block.has_marker("baz")
    assert not block.has_marker("qux")


def test_extract_blocks_preprocess_directives_line_numbers(tmp_path: Path) -> None:
    doc_path = tmp_path / "doc.adoc"
    doc_path.write_text(
        "= Title\n\n:flag:\nifdef::flag[]\n[source,python,test]\n----\nassert 1 == 1\n----\nendif::[]\n",
        encoding="utf-8",
    )
    blocks = extract_blocks_file(doc_path, preprocess_directives=True)
    assert len(blocks) == 1
    assert blocks[0].code == "assert 1 == 1"
    assert blocks[0].line == 6


def test_extract_docstring_tests_fast_check_skips_parse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asciidocstring

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("asciidocstring.parse should not be called")

    monkeypatch.setattr(asciidocstring, "parse", boom)
    assert extract_docstring_tests("Just a plain docstring.", fast_check=True) == []


def test_load_module_from_path_relative_imports(tmp_path: Path) -> None:
    pkg = tmp_path / "relpkg"
    sub = pkg / "sub"
    sub.mkdir(parents=True)
    (pkg / "__init__.py").write_text("TOP = 10\n", encoding="utf-8")
    (sub / "__init__.py").write_text("", encoding="utf-8")
    (sub / "helper.py").write_text("VAL = 32\n", encoding="utf-8")
    target = sub / "mod.py"
    target.write_text(
        "from .. import TOP\nfrom .helper import VAL\nTOTAL = TOP + VAL\n",
        encoding="utf-8",
    )

    mod = load_module_from_path(target)
    assert mod.TOTAL == 42  # type: ignore[attr-defined]


def test_failure_detail_populates_want_got_lineno() -> None:
    runner = PythonRunner()
    block = ExecutableBlock(
        language="python",
        code=">>> 1 + 1\n3",
        line=10,
        is_interactive=True,
        markers=("test",),
    )
    res = runner.run([block])
    assert len(res.failures) == 1
    assert res.failures[0].want.strip() == "3"
    assert res.failures[0].got.strip() == "2"
    assert res.failures[0].lineno == 10

    adoc = "= Doc\n\n[source,python,test]\n----\n>>> 2 + 2\n5\n----\n"
    result = run_adoc(adoc, fail_fast=False)
    assert result.failed == 1
    detail = result.failures[0]
    assert detail.want.strip() == "5"
    assert detail.got.strip() == "4"
    assert detail.lineno == 5


def test_language_runners_map_and_context_factory_hook() -> None:
    events: list[str] = []

    @contextmanager
    def ctx_factory(block: ExecutableBlock):
        events.append(f"enter:{block.line}")
        try:
            yield {"injected": 99}
        finally:
            events.append(f"exit:{block.line}")

    class CustomBashRunner:
        def run(self, blocks, *, globs=None, fail_fast=False, context_factory=None):
            for b in blocks:
                if context_factory:
                    with context_factory(b) as env:
                        events.append(f"run:{b.code}:{env.get('injected')}")
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    py_block = ExecutableBlock(
        language="python",
        code="assert injected == 99",
        line=2,
        markers=("test",),
    )
    sh_block = ExecutableBlock(
        language="sh",
        code="echo ok",
        line=5,
        markers=("test",),
    )
    runners: dict[str, LanguageRunner] = {
        "python": PythonRunner(),
        "sh": CustomBashRunner(),
    }
    res = run_blocks(
        [py_block, sh_block],
        language_runners=runners,
        context_factory=ctx_factory,
        fail_fast=True,
    )
    assert res.ok is True
    assert events == [
        "enter:2",
        "exit:2",
        "enter:5",
        "run:echo ok:99",
        "exit:5",
    ]


def test_isolated_test_block_does_not_leak_shared_state() -> None:
    adoc = (
        "= Doc\n\n"
        "[source,python,shared]\n----\nsecret = 123\n----\n\n"
        "[source,python,test]\n----\nassert 'secret' not in globals()\n----\n"
    )
    result = run_adoc(adoc, fail_fast=False)
    assert result.total == 2
    assert result.failed == 0
    assert result.ok is True


def test_bare_callouts_stripped_from_executable_block(tmp_path: Path) -> None:
    doc_path = tmp_path / "callout.adoc"
    doc_path.write_text(
        "= Doc\n\n[source,python,test]\n----\nx = 42 <1>\nassert x == 42\n----\n",
        encoding="utf-8",
    )
    blocks = extract_blocks_file(doc_path)
    assert len(blocks) == 1
    assert "<1>" not in blocks[0].code
    assert "x = 42" in blocks[0].code
    res = run_blocks(blocks, fail_fast=True)
    assert res.ok is True


def test_customlang_runner_via_run_adoc() -> None:
    seen: list[tuple[str, str, Any]] = []

    @contextmanager
    def ctx_factory(block: ExecutableBlock):
        seen.append(("enter", block.language, None))
        try:
            yield {"token": "abc"}
        finally:
            seen.append(("exit", block.language, None))

    class CustomLangRunner:
        def run(self, blocks, *, globs=None, fail_fast=False, context_factory=None):
            for b in blocks:
                if context_factory:
                    with context_factory(b) as env:
                        seen.append(("run", b.code, env.get("token")))
            return TestSuiteResult(total=len(blocks), passed=len(blocks), failed=0)

    adoc = "= Doc\n\n[source,customlang,test]\n----\nhello custom\n----\n"
    result = run_adoc(
        adoc,
        language_runners={"customlang": CustomLangRunner()},
        context_factory=ctx_factory,
    )
    assert result.total == 1
    assert result.passed == 1
    assert result.failed == 0
    assert seen == [
        ("enter", "customlang", None),
        ("run", "hello custom", "abc"),
        ("exit", "customlang", None),
    ]


def test_extract_blocks_relative_include(tmp_path: Path) -> None:
    inc = tmp_path / "snippet.adoc"
    inc.write_text(
        "[source,python,test]\n----\nassert 2 + 2 == 4\n----\n", encoding="utf-8"
    )
    main = tmp_path / "main.adoc"
    main.write_text("= Main\n\ninclude::snippet.adoc[]\n", encoding="utf-8")

    blocks = extract_blocks_file(main, preprocess_directives=True)
    assert len(blocks) == 1
    assert blocks[0].code == "assert 2 + 2 == 4"


def test_load_module_from_path_sys_modules_isolation(tmp_path: Path) -> None:
    import sys

    # Standalone file must not clobber existing sys.modules[stem]
    standalone = tmp_path / "types.py"
    standalone.write_text("CUSTOM = 7\n", encoding="utf-8")
    orig_types = sys.modules["types"]
    mod = load_module_from_path(standalone)
    assert mod.CUSTOM == 7  # type: ignore[attr-defined]
    assert sys.modules["types"] is orig_types

    # Two temp dirs with same-named pkg/__init__.py must stay isolated
    dir_a = tmp_path / "a"
    dir_b = tmp_path / "b"
    (dir_a / "samepkg").mkdir(parents=True)
    (dir_b / "samepkg").mkdir(parents=True)
    (dir_a / "samepkg" / "__init__.py").write_text("ID = 'A'\n", encoding="utf-8")
    (dir_b / "samepkg" / "__init__.py").write_text("ID = 'B'\n", encoding="utf-8")
    (dir_a / "samepkg" / "mod.py").write_text("from . import ID\n", encoding="utf-8")
    (dir_b / "samepkg" / "mod.py").write_text("from . import ID\n", encoding="utf-8")

    mod_a = load_module_from_path(dir_a / "samepkg" / "mod.py")
    mod_b = load_module_from_path(dir_b / "samepkg" / "mod.py")
    assert mod_a.ID == "A"  # type: ignore[attr-defined]
    assert mod_b.ID == "B"  # type: ignore[attr-defined]
    assert "samepkg" not in sys.modules


def test_extract_blocks_invalid_mode_raises() -> None:
    with pytest.raises(ValueError, match="Invalid execution mode"):
        extract_blocks("[source,python]\n----\nx = 1\n----\n", mode="bogus")  # type: ignore[arg-type]


def test_run_blocks_unregistered_language_and_custom_runner_failures() -> None:
    class FailingRunner:
        def run(self, blocks, *, globs=None, fail_fast=False, context_factory=None):
            if context_factory:
                with context_factory(blocks[0]) as env:
                    assert env == {"k": 1}
            detail = TestFailureDetail(
                lineno=blocks[0].line,
                got="err",
                want="ok",
                name="custom",
                message="custom failure",
            )
            if fail_fast:
                raise AsciiDoctestFailure(detail.message)
            return TestSuiteResult(total=1, passed=0, failed=1, failures=(detail,))

    unknown = ExecutableBlock(language="unknown_lang", code="noop", line=1)
    custom = ExecutableBlock(language="failing_lang", code="fail", line=2)

    # Unregistered language is skipped
    res_skip = run_blocks([unknown])
    assert res_skip == TestSuiteResult(total=0, passed=0, failed=0, failures=())

    # Custom runner failure with fail_fast=False
    res_fail = run_blocks(
        [custom],
        globs={"k": 1},
        language_runners={"failing_lang": FailingRunner()},
    )
    assert res_fail.failed == 1
    assert res_fail.ok is False
    assert res_fail.failures[0].message == "custom failure"

    # Custom runner failure with fail_fast=True
    with pytest.raises(AsciiDoctestFailure, match="custom failure"):
        run_blocks(
            [custom],
            globs={"k": 1},
            fail_fast=True,
            language_runners={"failing_lang": FailingRunner()},
        )


def test_extract_docstring_tests_eager_handles_google_examples() -> None:
    """mode='eager' extracts Google Examples directly from DocstringExample without Lark."""
    from unittest.mock import patch

    from asciidoctest.parser import extract_docstring_tests

    doc = (
        "Summary line.\n\n"
        "Examples:\n"
        "    ```python\n"
        "    x = 1 + 1\n"
        "    assert x == 2\n"
        "    ```\n"
    )
    with patch(
        "asciidoctrine.parse_ast",
        side_effect=AssertionError("AsciiDoc parser should not be called"),
    ):
        blocks = extract_docstring_tests(doc, mode="eager")
    assert len(blocks) == 1
    assert blocks[0].language == "python"
    assert blocks[0].code == "x = 1 + 1\nassert x == 2"


def test_extract_docstring_tests_google_with_prompt_routes_to_auto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Google/NumPy docstrings with >>> route to style='auto', not 'asciidoc'."""
    import asciidocstring

    seen_styles: list[str] = []
    real_parse = asciidocstring.parse

    def spy_parse(text: str, *, style: str = "asciidoc", **kwargs: Any) -> Any:
        seen_styles.append(style)
        return real_parse(text, style=style, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(asciidocstring, "parse", spy_parse)

    doc = "Add two numbers.\n\nExamples:\n    >>> 1 + 2\n    3\n"
    blocks = extract_docstring_tests(doc, mode="eager")
    assert seen_styles == ["auto"]
    assert len(blocks) == 1
    assert blocks[0].is_interactive is True
    assert ">>> 1 + 2" in blocks[0].code

    adoc_doc = (
        "Summary.\n\nExamples:\n\n[source,python,test]\n----\n>>> 2 + 2\n4\n----\n"
    )
    seen_styles.clear()
    adoc_blocks = extract_docstring_tests(adoc_doc, mode="explicit")
    assert seen_styles == ["auto"]
    assert len(adoc_blocks) == 1

    numpy_doc = (
        "Add.\n\n"
        "Parameters\n"
        "----------\n"
        "x : int\n"
        "    Val.\n\n"
        "Examples\n"
        "--------\n"
        ">>> 1 + 2\n"
        "3\n"
    )
    seen_styles.clear()
    numpy_blocks = extract_docstring_tests(numpy_doc, mode="eager")
    assert seen_styles == ["auto"]
    assert len(numpy_blocks) == 1
    assert numpy_blocks[0].is_interactive is True
    assert ">>> 1 + 2" in numpy_blocks[0].code

    google_fenced = "Add.\n\nExamples:\n    ```python\n    x = 1\n    ```\n"
    seen_styles.clear()
    fenced_blocks = extract_docstring_tests(google_fenced, mode=None)
    assert seen_styles == ["auto"]
    assert len(fenced_blocks) == 1
    assert "x = 1" in fenced_blocks[0].code
