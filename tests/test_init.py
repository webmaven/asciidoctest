"""Tests for top-level package exports and __init__.py definitions in asciidoctest."""

import inspect

from asciidoctrine import AsciiDocError

import asciidoctest
from asciidoctest import (
    AsciiDocTestFailure,
    DocFileSuite,
    DocTestSuite,
    ExecutionMode,
    extract_blocks,
    extract_blocks_file,
    run_adoc,
    run_blocks,
    run_docstrings,
)
from asciidoctest.docstring_extractor import (
    run_adoc as _orig_run_adoc,
)
from asciidoctest.docstring_extractor import (
    run_docstrings as _orig_run_docstrings,
)
from asciidoctest.parser import (
    extract_blocks as _orig_extract_blocks,
)
from asciidoctest.parser import (
    extract_blocks_file as _orig_extract_blocks_file,
)
from asciidoctest.runner import AsciiDocTestFailure as _orig_AsciiDocTestFailure
from asciidoctest.runner import run_blocks as _orig_run_blocks
from asciidoctest.unittest_integration import (
    DocFileSuite as _orig_DocFileSuite,
)
from asciidoctest.unittest_integration import (
    DocTestSuite as _orig_DocTestSuite,
)


def test_all_attribute_contents() -> None:
    """Verify __all__ is defined and contains all expected public symbols."""
    expected_exports = [
        "__version__",
        "AsciiDocTestError",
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
    ]
    assert hasattr(asciidoctest, "__all__")
    assert isinstance(asciidoctest.__all__, list)
    assert asciidoctest.__all__ == expected_exports

    # Demoted / retired symbols must not be in top-level namespace or __all__
    for retired in (
        "load_module_from_path",
        "extract_test_blocks",
        "run_adoc_tests",
        "extract_and_run_docstring_tests",
    ):
        assert retired not in asciidoctest.__all__
        assert not hasattr(asciidoctest, retired)


def test_import_identity() -> None:
    """Verify symbols imported from top-level asciidoctest match originating modules."""
    assert AsciiDocTestFailure is _orig_AsciiDocTestFailure
    assert DocFileSuite is _orig_DocFileSuite
    assert DocTestSuite is _orig_DocTestSuite
    assert extract_blocks is _orig_extract_blocks
    assert extract_blocks_file is _orig_extract_blocks_file
    assert run_adoc is _orig_run_adoc
    assert run_blocks is _orig_run_blocks
    assert run_docstrings is _orig_run_docstrings
    assert ExecutionMode is not None


def test_module_attributes_accessible() -> None:
    """Verify all items in __all__ are accessible via getattr on asciidoctest."""
    for name in asciidoctest.__all__:
        assert hasattr(asciidoctest, name)
        obj = getattr(asciidoctest, name)
        assert obj is not None


def test_exported_callables_and_types() -> None:
    """Verify types and callable signatures of exported symbols."""
    assert inspect.isclass(asciidoctest.AsciiDocTestError)
    assert issubclass(asciidoctest.AsciiDocTestError, Exception)
    assert not issubclass(asciidoctest.AsciiDocTestError, AsciiDocError)
    assert inspect.isclass(asciidoctest.AsciiDocTestFailure)
    assert issubclass(asciidoctest.AsciiDocTestFailure, asciidoctest.AsciiDocTestError)
    assert issubclass(asciidoctest.AsciiDocTestFailure, AssertionError)
    assert not issubclass(asciidoctest.AsciiDocTestFailure, AsciiDocError)

    assert callable(asciidoctest.DocFileSuite)
    assert callable(asciidoctest.DocTestSuite)
    assert inspect.isfunction(asciidoctest.extract_blocks)
    assert inspect.isfunction(asciidoctest.extract_blocks_file)
    assert inspect.isfunction(asciidoctest.run_blocks)
    assert inspect.isfunction(asciidoctest.run_adoc)
    assert inspect.isfunction(asciidoctest.run_docstrings)

    sig_file = inspect.signature(asciidoctest.DocFileSuite)
    assert sig_file.parameters["mode"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig_file.parameters["mode"].default == "explicit"

    sig_test = inspect.signature(asciidoctest.DocTestSuite)
    assert sig_test.parameters["mode"].kind is inspect.Parameter.KEYWORD_ONLY
    assert sig_test.parameters["mode"].default == "explicit"
