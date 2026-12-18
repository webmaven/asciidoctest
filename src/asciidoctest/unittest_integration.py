import pathlib
import types
import unittest
from typing import Any

from asciidoctest.core import iter_module_docstrings, resolve_module
from asciidoctest.parser import extract_docstring_tests, parse_adoc_tests
from asciidoctest.runner import run_test_blocks


class AsciiDocTestCase(unittest.TestCase):
    """TestCase representing sequential execution of test blocks in an .adoc file."""

    def __init__(self, name: str, blocks: list[Any], description: str = "") -> None:
        super().__init__()
        self._name = name
        self._blocks = blocks
        self._description = description

    def runTest(self) -> None:
        shared_globals: dict[str, Any] = {}
        run_test_blocks(self._blocks, shared_globals)

    def id(self) -> str:
        return self._name

    def shortDescription(self) -> str | None:
        return self._description or self._name

    def __str__(self) -> str:
        return f"{self._name} ({self.__class__.__module__}.{self.__class__.__name__})"


class DocstringTestCase(unittest.TestCase):
    """TestCase representing execution of Python docstring tests in module scope."""

    def __init__(
        self,
        name: str,
        blocks: list[Any],
        module_globals: dict[str, Any],
        description: str = "",
    ) -> None:
        super().__init__()
        self._name = name
        self._blocks = blocks
        self._module_globals = module_globals
        self._description = description

    def runTest(self) -> None:
        # Execute in a copy of the module globals to avoid state leakage across docstrings
        globals_copy = dict(self._module_globals)
        run_test_blocks(self._blocks, globals_copy)

    def id(self) -> str:
        return self._name

    def shortDescription(self) -> str | None:
        return self._description or self._name

    def __str__(self) -> str:
        return f"{self._name} ({self.__class__.__module__}.{self.__class__.__name__})"


def DocFileSuite(*paths: str | pathlib.Path, **kwargs: Any) -> unittest.TestSuite:
    """
    Creates a unittest.TestSuite for running test blocks extracted from AsciiDoc files.
    """
    mode = kwargs.get("mode", "explicit")
    suite = unittest.TestSuite()

    for path_str in paths:
        path = pathlib.Path(path_str)
        content = path.read_text("utf-8")
        blocks = parse_adoc_tests(content, mode=mode)
        if blocks:
            test_case = AsciiDocTestCase(
                name=f"DocFile_{path.stem}",
                blocks=blocks,
                description=f"AsciiDoc tests from {path.name}",
            )
            suite.addTest(test_case)

    return suite


def DocTestSuite(module: str | types.ModuleType, **kwargs: Any) -> unittest.TestSuite:
    """
    Creates a unittest.TestSuite for running AsciiDoc docstring tests from a module.
    """
    mode = kwargs.get("mode", "explicit")

    mod = resolve_module(module)
    suite = unittest.TestSuite()

    for name, docstring in iter_module_docstrings(mod):
        try:
            tests = extract_docstring_tests(docstring, mode=mode)
            if tests:
                test_case = DocstringTestCase(
                    name=f"Docstring_{name}",
                    blocks=tests,
                    module_globals=mod.__dict__,
                    description=f"Docstring tests for {name}",
                )
                suite.addTest(test_case)
        except Exception:
            pass

    return suite
