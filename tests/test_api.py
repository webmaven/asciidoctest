"""Tests for the public programmatic API: run_adoc, run_docstrings, run_blocks,
and dataclass result types."""

import pathlib
import textwrap
from dataclasses import is_dataclass

import pytest

from asciidoctest import (
    AsciiDoctestFailure,
    TestFailureDetail,
    TestSuiteResult,
    run_adoc,
    run_adoc_file,
    run_docstrings,
)

# ---------------------------------------------------------------------------
# Dataclass structural tests
# ---------------------------------------------------------------------------


def test_test_suite_result_is_dataclass_with_failures_tuple(
    tmp_path: pathlib.Path,
) -> None:
    """TestSuiteResult always includes a 'failures' tuple and ok property."""
    py = tmp_path / "ok.py"
    py.write_text(
        textwrap.dedent('''\
        def f():
            """
            [source,python,test]
            ----
            assert 1 == 1
            ----
            """
            pass
        '''),
        encoding="utf-8",
    )
    result = run_docstrings(py)
    assert is_dataclass(result)
    assert isinstance(result.failures, tuple)
    assert result.passed == 1
    assert result.total == 1
    assert result.failed == 0
    assert result.ok is True


# ---------------------------------------------------------------------------
# run_docstrings: fail_fast=False (default) collects all failures
# ---------------------------------------------------------------------------


def test_run_docstrings_fail_fast_default_collects_all_failures(
    tmp_path: pathlib.Path,
) -> None:
    """fail_fast defaults to False and collects every failure."""
    py_file = tmp_path / "multi_fail.py"
    py_file.write_text(
        textwrap.dedent('''\
        def block_one():
            """
            [source,python,test]
            ----
            assert 1 == 2
            ----
            """
            pass

        def block_two():
            """
            [source,python,test]
            ----
            assert 3 == 4
            ----
            """
            pass
        '''),
        encoding="utf-8",
    )
    result = run_docstrings(py_file)
    assert result.failed == 2
    assert result.total == 2
    assert result.passed == 0
    assert result.ok is False
    assert len(result.failures) == 2


def test_run_docstrings_returns_dataclass_detail(tmp_path: pathlib.Path) -> None:
    """Return value must be a proper TestSuiteResult with TestFailureDetail items."""
    py_file = tmp_path / "one_fail.py"
    py_file.write_text(
        textwrap.dedent('''\
        def bad():
            """
            [source,python,test]
            ----
            assert False
            ----
            """
            pass
        '''),
        encoding="utf-8",
    )
    result = run_docstrings(py_file, fail_fast=False)
    assert isinstance(result, TestSuiteResult)
    assert len(result.failures) == 1
    detail = result.failures[0]
    assert isinstance(detail, TestFailureDetail)
    assert detail.lineno >= 1
    assert detail.name
    assert detail.message


def test_run_docstrings_partial_pass(tmp_path: pathlib.Path) -> None:
    """fail_fast=False counts passing blocks correctly even alongside failures."""
    py_file = tmp_path / "mixed.py"
    py_file.write_text(
        textwrap.dedent('''\
        def good():
            """
            [source,python,test]
            ----
            assert 1 == 1
            ----
            """
            pass

        def bad():
            """
            [source,python,test]
            ----
            assert 1 == 2
            ----
            """
            pass
        '''),
        encoding="utf-8",
    )
    result = run_docstrings(py_file, fail_fast=False)
    assert result.total == 2
    assert result.passed == 1
    assert result.failed == 1
    assert len(result.failures) == 1


# ---------------------------------------------------------------------------
# run_docstrings: fail_fast=True raises on first failure
# ---------------------------------------------------------------------------


def test_run_docstrings_fail_fast_true_raises_on_first(tmp_path: pathlib.Path) -> None:
    """fail_fast=True must raise AsciiDoctestFailure immediately."""
    py_file = tmp_path / "early_fail.py"
    py_file.write_text(
        textwrap.dedent('''\
        def block_one():
            """
            [source,python,test]
            ----
            assert 1 == 2
            ----
            """
            pass

        def block_two():
            """
            [source,python,test]
            ----
            assert 3 == 4
            ----
            """
            pass
        '''),
        encoding="utf-8",
    )
    with pytest.raises(AsciiDoctestFailure):
        run_docstrings(py_file, fail_fast=True)


# ---------------------------------------------------------------------------
# __version__ export
# ---------------------------------------------------------------------------


def test_version_exported() -> None:
    """__version__ must match the package metadata version."""
    import importlib.metadata

    import asciidoctest

    assert asciidoctest.__version__ == importlib.metadata.version("asciidoctest")


# ---------------------------------------------------------------------------
# run_adoc & run_adoc_file: .adoc file, raw string, directory
# ---------------------------------------------------------------------------


def test_run_adoc_from_adoc_file(tmp_path: pathlib.Path) -> None:
    adoc = tmp_path / "test.adoc"
    adoc.write_text(
        "= Doc\n\n[source,python,test]\n----\nassert 1 == 1\n----\n",
        encoding="utf-8",
    )
    result = run_adoc_file(adoc)
    assert result.total == 1
    assert result.passed == 1
    assert result.failed == 0
    assert result.ok is True


def test_run_adoc_globs(tmp_path: pathlib.Path) -> None:
    adoc = tmp_path / "globs.adoc"
    adoc.write_text(
        "= Doc\n\n[source,python,test]\n----\nassert ENGINE == 'test'\n----\n",
        encoding="utf-8",
    )
    seed = {"ENGINE": "test"}
    result = run_adoc_file(adoc, globs=seed)
    assert result.passed == 1
    assert seed == {"ENGINE": "test"}


def test_run_adoc_fail_fast_false(tmp_path: pathlib.Path) -> None:
    """fail_fast=False on .adoc collects all block failures."""
    adoc = tmp_path / "multi.adoc"
    adoc.write_text(
        textwrap.dedent("""\
        = D

        [source,python,test]
        ----
        assert 1 == 2
        ----

        [source,python,test]
        ----
        assert 3 == 4
        ----
        """),
        encoding="utf-8",
    )
    result = run_adoc_file(adoc, fail_fast=False)
    assert result.failed == 2
    assert result.total == 2
    assert result.ok is False


def test_run_adoc_fail_fast_true_raises(tmp_path: pathlib.Path) -> None:
    """fail_fast=True on .adoc raises AsciiDoctestFailure immediately."""
    adoc = tmp_path / "fail.adoc"
    adoc.write_text(
        "= D\n\n[source,python,test]\n----\nassert 1 == 2\n----\n",
        encoding="utf-8",
    )
    with pytest.raises(AsciiDoctestFailure):
        run_adoc_file(adoc, fail_fast=True)


def test_run_adoc_from_adoc_string_content() -> None:
    """run_adoc parses raw AsciiDoc content strings only."""
    raw = "= D\n\n[source,python,test]\n----\nassert 2 + 2 == 4\n----\n"
    result = run_adoc(raw)
    assert result.passed == 1


def test_run_adoc_and_run_adoc_file_path_handling(tmp_path: pathlib.Path) -> None:
    missing = tmp_path / "missing.adoc"
    with pytest.raises(FileNotFoundError):
        run_adoc_file(missing)
    with pytest.raises(FileNotFoundError):
        run_adoc_file(str(missing))

    # run_adoc never sniffs filesystem paths even if a matching file exists
    existing = tmp_path / "literal.adoc"
    existing.write_text(
        "= D\n\n[source,python,test]\n----\nassert 1 == 2\n----\n",
        encoding="utf-8",
    )
    res_literal = run_adoc(str(existing))
    assert res_literal.total == 0
    assert res_literal.ok is True


def test_run_adoc_dir_discovers_adoc_files(tmp_path: pathlib.Path) -> None:
    adoc = tmp_path / "test.adoc"
    adoc.write_text(
        "= Doc\n\n[source,python,test]\n----\nassert 1 == 1\n----\n",
        encoding="utf-8",
    )
    result = run_adoc_file(tmp_path)
    assert result.total == 1
    assert result.passed == 1


def test_run_adoc_file_dir_failure_populates_source(tmp_path: pathlib.Path) -> None:
    failing = tmp_path / "bad.adoc"
    failing.write_text(
        "= Doc\n\n[source,python,test]\n----\nassert 1 == 2\n----\n",
        encoding="utf-8",
    )
    result = run_adoc_file(tmp_path, fail_fast=False)
    assert result.failed == 1
    assert len(result.failures) == 1
    assert result.failures[0].source == str(failing)


def test_result_dataclasses_have_pytest_collection_disabled() -> None:
    assert TestFailureDetail.__test__ is False
    assert TestSuiteResult.__test__ is False


def test_run_adoc_multiline_string_no_os_error() -> None:
    source = "= Doc\n\n[source,python,test]\n----\nassert True\n----\n"
    result = run_adoc(source)
    assert result.total == 1
    assert result.passed == 1


# ---------------------------------------------------------------------------
# __init__.py exports
# ---------------------------------------------------------------------------


def test_init_exports() -> None:
    import asciidoctest

    assert hasattr(asciidoctest, "__version__")
    assert hasattr(asciidoctest, "run_adoc")
    assert hasattr(asciidoctest, "run_adoc_file")
    assert hasattr(asciidoctest, "run_docstrings")
    assert hasattr(asciidoctest, "run_blocks")
    assert hasattr(asciidoctest, "extract_blocks")
    assert hasattr(asciidoctest, "extract_blocks_file")
    assert hasattr(asciidoctest, "ExecutionMode")
    assert not hasattr(asciidoctest, "run_adoc_tests")
    assert not hasattr(asciidoctest, "extract_and_run_docstring_tests")
    assert not hasattr(asciidoctest, "extract_test_blocks")
    assert not hasattr(asciidoctest, "load_module_from_path")
    assert hasattr(asciidoctest, "TestSuiteResult")
    assert hasattr(asciidoctest, "TestFailureDetail")


# ---------------------------------------------------------------------------
# run_docstrings: ModuleType & directory sources
# ---------------------------------------------------------------------------


def test_run_docstrings_from_module_type() -> None:
    """run_docstrings accepts a types.ModuleType."""
    import types

    mod = types.ModuleType("_test_api_run_adoc_module")
    mod.__doc__ = textwrap.dedent("""
        [source,python,test]
        ----
        assert 1 == 1
        ----
    """)
    result = run_docstrings(mod)
    assert result.total == 1
    assert result.passed == 1
    assert result.failed == 0


def test_run_docstrings_from_module_type_with_nested_class() -> None:
    """run_docstrings with a module containing a class exercises nested traversal."""
    import types

    mod = types.ModuleType("_test_api_run_adoc_nested")
    mod.__name__ = "_test_api_run_adoc_nested"

    class _Inner:
        """
        [source,python,test]
        ----
        assert 2 + 2 == 4
        ----
        """

    _Inner.__module__ = mod.__name__
    mod._Inner = _Inner  # type: ignore[attr-defined]
    result = run_docstrings(mod)
    assert result.total >= 1
    assert result.failed == 0


def test_run_docstrings_from_module_type_fail_fast_false() -> None:
    """run_docstrings with a module and fail_fast=False collects failures."""
    import types

    mod = types.ModuleType("_test_api_run_adoc_fail_collect")
    mod.__doc__ = textwrap.dedent("""
        [source,python,test]
        ----
        assert 1 == 2
        ----
    """)
    result = run_docstrings(mod, fail_fast=False)
    assert result.failed == 1
    assert len(result.failures) == 1


def test_run_docstrings_from_directory(tmp_path: pathlib.Path) -> None:
    """run_docstrings with a directory recurses into .py files."""
    sub = tmp_path / "pkg"
    sub.mkdir()
    (sub / "__init__.py").write_text("", encoding="utf-8")
    (sub / "util.py").write_text(
        textwrap.dedent("""\
        def helper():
            \"\"\"
            [source,python,test]
            ----
            assert 3 == 3
            ----
            \"\"\"
            pass
        """),
        encoding="utf-8",
    )
    result = run_docstrings(tmp_path)
    assert result.total >= 1
    assert result.failed == 0
