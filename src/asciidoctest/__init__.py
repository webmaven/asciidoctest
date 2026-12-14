from asciidoctest.core import (
    ExecutableBlock,
    LanguageRunner,
    TestFailureDetail,
    extract_test_blocks,
    load_module_from_path,
    register_language_runner,
)
from asciidoctest.docstring_extractor import (
    TestSuiteResult,
    extract_and_run_docstring_tests,
    run_adoc_tests,
)
from asciidoctest.runner import AsciiDocTestFailure
from asciidoctest.unittest_integration import DocFileSuite, DocTestSuite

test_docstrings = extract_and_run_docstring_tests

__all__ = [
    "AsciiDocTestFailure",
    "DocFileSuite",
    "DocTestSuite",
    "run_adoc_tests",
    "extract_and_run_docstring_tests",
    "test_docstrings",
    "TestSuiteResult",
    "TestFailureDetail",
    "ExecutableBlock",
    "LanguageRunner",
    "register_language_runner",
    "extract_test_blocks",
    "load_module_from_path",
]
