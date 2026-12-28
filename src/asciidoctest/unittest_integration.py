import os
import pathlib
import types
import unittest
from collections.abc import Sequence
from typing import Any

from asciidoctest.core import (
    ExecutableBlock,
    ExecutionMode,
    TestFailureDetail,
)
from asciidoctest.module_loader import (
    iter_module_docstrings,
    resolve_module,
)
from asciidoctest.parser import extract_blocks_file, extract_docstring_tests
from asciidoctest.runner import AsciiDoctestFailure, run_blocks

__all__ = [
    "AsciiDoctestCase",
    "DocFileSuite",
    "DocTestSuite",
    "DocstringTestCase",
]


class AsciiDoctestCase(unittest.TestCase):
    """TestCase representing sequential execution of test blocks in an .adoc file."""

    def __init__(
        self, name: str, blocks: Sequence[ExecutableBlock], description: str = ""
    ) -> None:
        super().__init__()
        self._name = name
        self._blocks = blocks
        self._description = description

    def runTest(self) -> None:
        shared_globals: dict[str, Any] = {}
        run_blocks(self._blocks, globs=shared_globals, fail_fast=True)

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
        blocks: Sequence[ExecutableBlock],
        module_globals: dict[str, Any],
        description: str = "",
        parse_error: Exception | None = None,
    ) -> None:
        super().__init__()
        self._name = name
        self._blocks = blocks
        self._module_globals = module_globals
        self._description = description
        self._parse_error = parse_error

    def runTest(self) -> None:
        if self._parse_error is not None:
            msg = f"[{self._name}] {self._parse_error}"
            detail = TestFailureDetail(
                lineno=1,
                got=str(self._parse_error),
                want="",
                name=self._name,
                message=msg,
            )
            raise AsciiDoctestFailure(msg, detail=detail) from self._parse_error
        # Execute in a copy of the module globals to avoid state leakage across docstrings
        globals_copy = dict(self._module_globals)
        run_blocks(self._blocks, globs=globals_copy, fail_fast=True)

    def id(self) -> str:
        return self._name

    def shortDescription(self) -> str | None:
        return self._description or self._name

    def __str__(self) -> str:
        return f"{self._name} ({self.__class__.__module__}.{self.__class__.__name__})"


def DocFileSuite(
    *paths: str | os.PathLike[str], mode: ExecutionMode = "explicit"
) -> unittest.TestSuite:
    """
    Create a ``unittest.TestSuite`` for running test blocks extracted from AsciiDoc files.
    """
    suite = unittest.TestSuite()

    for path_like in paths:
        path = pathlib.Path(path_like)
        blocks = extract_blocks_file(path, mode=mode)
        if blocks:
            test_case = AsciiDoctestCase(
                name=f"DocFile_{path.stem}",
                blocks=blocks,
                description=f"AsciiDoc tests from {path.name}",
            )
            suite.addTest(test_case)

    return suite


def DocTestSuite(
    module: str | types.ModuleType,
    *,
    mode: ExecutionMode = "explicit",
    strict: bool = True,
) -> unittest.TestSuite:
    """
    Create a ``unittest.TestSuite`` for running AsciiDoc docstring tests from a module.
    """
    if mode not in ("explicit", "eager"):
        raise ValueError(f"Invalid execution mode: {mode!r}")
    mod = resolve_module(module)
    suite = unittest.TestSuite()

    for name, docstring in iter_module_docstrings(mod):
        from asciidoctrine import AsciiDocError

        try:
            tests = extract_docstring_tests(docstring, mode=mode, strict=strict)
            if tests:
                test_case = DocstringTestCase(
                    name=f"Docstring_{name}",
                    blocks=tests,
                    module_globals=mod.__dict__,
                    description=f"Docstring tests for {name}",
                )
                suite.addTest(test_case)
        except AsciiDocError as exc:
            suite.addTest(
                DocstringTestCase(
                    name=f"Docstring_{name}",
                    blocks=[],
                    module_globals=mod.__dict__,
                    description=f"Docstring tests for {name}",
                    parse_error=exc,
                )
            )
        except ValueError:
            raise

    return suite
