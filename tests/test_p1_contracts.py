from contextlib import contextmanager
from dataclasses import is_dataclass
from pathlib import Path
from typing import Any

import pytest

from asciidoctest import (
    ExecutableBlock,
    LanguageRunner,
    TestFailureDetail,
    extract_test_blocks,
    load_module_from_path,
    register_language_runner,
    run_adoc_tests,
)
from asciidoctest.core import LANGUAGE_RUNNERS
from asciidoctest.parser import extract_docstring_tests
from asciidoctest.runner import PythonRunner, run_test_blocks


def test_executable_block_is_frozen_dataclass():
    assert is_dataclass(ExecutableBlock)
    block = ExecutableBlock(language="python", code="print(1)", line=10)
    with pytest.raises(Exception, match=".*"):
        block.code = "print(2)"


def test_extract_test_blocks_fast_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import asciidoctest.core as core

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("parse_to_ast should not be called when fast_check skips")

    monkeypatch.setattr(core, "parse_to_ast", boom)
    doc_path = tmp_path / "doc.adoc"
    doc_path.write_text("= Title\n\nNo markers here.", encoding="utf-8")
    blocks = extract_test_blocks(doc_path)
    assert blocks == []


def test_extract_test_blocks_with_markers(tmp_path: Path):
    doc_path = tmp_path / "doc.adoc"
    doc_path.write_text(
        "= Title\n\n[source,python]\n----\nprint('hello')\n----\n",
        encoding="utf-8",
    )
    blocks = extract_test_blocks(doc_path, fast_check=True)
    assert len(blocks) == 1
    assert blocks[0].language == "python"
    assert blocks[0].code == "print('hello')"
    assert blocks[0].line == 5


def test_load_module_from_path_nested(tmp_path: Path):
    pkg_dir = tmp_path / "my_pkg" / "nested"
    pkg_dir.mkdir(parents=True)
    (tmp_path / "my_pkg" / "__init__.py").touch()
    (pkg_dir / "__init__.py").write_text("my_var = 42", encoding="utf-8")

    mod = load_module_from_path(pkg_dir / "__init__.py")
    assert mod.my_var == 42
    assert mod.__name__ == "my_pkg.nested"


def test_test_failure_detail_fields():
    detail = TestFailureDetail(
        name="test",
        message="failed",
        lineno=10,
        want="42",
        got="43",
    )
    assert detail["want"] == "42"
    assert detail["got"] == "43"
    assert detail["lineno"] == 10


class DummyRunner(LanguageRunner):
    def run(self, blocks, context_factory=None):
        return []


def test_language_runner_protocol():
    class RecordingRunner:
        def __init__(self) -> None:
            self.seen: list[str] = []

        def run(self, blocks, context_factory=None):
            for b in blocks:
                self.seen.append(b.code)
            return []

    runner = RecordingRunner()
    assert callable(getattr(runner, "run", None))
    register_language_runner("dummy_lang", runner)
    try:
        block = ExecutableBlock(language="dummy_lang", code="echo hi", line=1)
        run_test_blocks([block])
        assert runner.seen == ["echo hi"]
    finally:
        LANGUAGE_RUNNERS.pop("dummy_lang", None)


def test_executable_block_has_marker():
    block = ExecutableBlock(
        language="python",
        code="print('hi')",
        line=1,
        _markers=["foo"],
        _roles=["bar"],
        _attributes={"positional": ["baz"]},
    )
    assert block.has_marker("foo")
    assert block.has_marker("bar")
    assert block.has_marker("baz")
    assert not block.has_marker("qux")


def test_extract_test_blocks_preprocess_directives_line_numbers(tmp_path: Path):
    doc_path = tmp_path / "doc.adoc"
    doc_path.write_text(
        "= Title\n\n:flag:\nifdef::flag[]\n[source,python,test]\n----\nassert 1 == 1\n----\nendif::[]\n",
        encoding="utf-8",
    )
    blocks = extract_test_blocks(doc_path, preprocess_directives=True)
    assert len(blocks) == 1
    assert blocks[0].code == "assert 1 == 1"
    assert blocks[0].line == 6


def test_extract_docstring_tests_fast_check_skips_parse(
    monkeypatch: pytest.MonkeyPatch,
):
    import asciidocstring

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("asciidocstring.parse should not be called")

    monkeypatch.setattr(asciidocstring, "parse", boom)
    assert extract_docstring_tests("Just a plain docstring.", fast_check=True) == []


def test_load_module_from_path_relative_imports(tmp_path: Path):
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
    assert mod.TOTAL == 42


def test_failure_detail_populates_want_got_lineno():
    runner = PythonRunner()
    block = ExecutableBlock(
        language="python",
        code=">>> 1 + 1\n3",
        line=10,
        is_interactive=True,
        _markers=["test"],
    )
    failures = runner.run([block])
    assert len(failures) == 1
    assert failures[0]["want"].strip() == "3"
    assert failures[0]["got"].strip() == "2"
    assert failures[0]["lineno"] == 10

    adoc = "= Doc\n\n[source,python,test]\n----\n>>> 2 + 2\n5\n----\n"
    result = run_adoc_tests(adoc, fail_fast=False)
    assert result["failed"] == 1
    detail = result["failures"][0]
    assert detail["want"].strip() == "5"
    assert detail["got"].strip() == "4"
    assert detail["lineno"] == 5


def test_language_runners_map_and_context_factory_hook():
    events: list[str] = []

    @contextmanager
    def ctx_factory(block: ExecutableBlock):
        events.append(f"enter:{block.line}")
        try:
            yield {"injected": 99}
        finally:
            events.append(f"exit:{block.line}")

    class CustomBashRunner:
        def run(self, blocks, context_factory=None):
            for b in blocks:
                if context_factory:
                    with context_factory(b) as env:
                        events.append(f"run:{b.code}:{env.get('injected')}")
            return []

    py_block = ExecutableBlock(
        language="python",
        code="assert injected == 99",
        line=2,
        _markers=["test"],
    )
    sh_block = ExecutableBlock(
        language="sh",
        code="echo ok",
        line=5,
        _markers=["test"],
    )
    runners: dict[str, LanguageRunner] = {
        "python": PythonRunner(),
        "sh": CustomBashRunner(),
    }
    run_test_blocks(
        [py_block, sh_block], language_runners=runners, context_factory=ctx_factory
    )
    assert events == [
        "enter:2",
        "exit:2",
        "enter:5",
        "run:echo ok:99",
        "exit:5",
    ]


def test_isolated_test_block_does_not_leak_shared_state():
    adoc = (
        "= Doc\n\n"
        "[source,python,shared]\n----\nsecret = 123\n----\n\n"
        "[source,python,test]\n----\nassert 'secret' not in globals()\n----\n"
    )
    result = run_adoc_tests(adoc, fail_fast=False)
    assert result["total"] == 2
    assert result["failed"] == 0


def test_bare_callouts_stripped_from_executable_block(tmp_path: Path):
    doc_path = tmp_path / "callout.adoc"
    doc_path.write_text(
        "= Doc\n\n[source,python,test]\n----\nx = 42 <1>\nassert x == 42\n----\n",
        encoding="utf-8",
    )
    blocks = extract_test_blocks(doc_path)
    assert len(blocks) == 1
    assert "<1>" not in blocks[0].code
    assert "x = 42" in blocks[0].code
    run_test_blocks(blocks)


def test_customlang_runner_via_run_adoc_tests():
    seen: list[tuple[str, str, Any]] = []

    @contextmanager
    def ctx_factory(block: ExecutableBlock):
        seen.append(("enter", block.language, None))
        try:
            yield {"token": "abc"}
        finally:
            seen.append(("exit", block.language, None))

    class CustomLangRunner:
        def run(self, blocks, context_factory=None):
            for b in blocks:
                if context_factory:
                    with context_factory(b) as env:
                        seen.append(("run", b.code, env.get("token")))
            return []

    adoc = "= Doc\n\n[source,customlang,test]\n----\nhello custom\n----\n"
    result = run_adoc_tests(
        adoc,
        language_runners={"customlang": CustomLangRunner()},
        context_factory=ctx_factory,
    )
    assert result["total"] == 1
    assert result["passed"] == 1
    assert result["failed"] == 0
    assert seen == [
        ("enter", "customlang", None),
        ("run", "hello custom", "abc"),
        ("exit", "customlang", None),
    ]


def test_extract_test_blocks_relative_include(tmp_path: Path):
    inc = tmp_path / "snippet.adoc"
    inc.write_text(
        "[source,python,test]\n----\nassert 2 + 2 == 4\n----\n", encoding="utf-8"
    )
    main = tmp_path / "main.adoc"
    main.write_text("= Main\n\ninclude::snippet.adoc[]\n", encoding="utf-8")

    blocks = extract_test_blocks(main, preprocess_directives=True)
    assert len(blocks) == 1
    assert blocks[0].code == "assert 2 + 2 == 4"


def test_load_module_from_path_sys_modules_isolation(tmp_path: Path):
    import sys

    # Standalone file must not clobber existing sys.modules[stem]
    standalone = tmp_path / "types.py"
    standalone.write_text("CUSTOM = 7\n", encoding="utf-8")
    orig_types = sys.modules["types"]
    mod = load_module_from_path(standalone)
    assert mod.CUSTOM == 7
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
    assert mod_a.ID == "A"
    assert mod_b.ID == "B"
    assert "samepkg" not in sys.modules
