from __future__ import annotations

import pathlib
import re
import types
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pytest

from asciidoctest.core import MARKER_REGEX

if TYPE_CHECKING:
    from asciidoctest.core import ExecutableBlock, ExecutionMode

__all__ = [
    "AsciiDocFile",
    "AsciiDocItem",
    "DocstringTestItem",
    "PythonDocstringFile",
    "pytest_addoption",
    "pytest_collect_file",
]


@dataclass(frozen=True, slots=True)
class _EmptyFixtureInfo:
    """Minimal read-only stub for third-party plugins (e.g. pytest-pyodide) that inspect ``item._fixtureinfo.argnames``."""

    argnames: tuple[str, ...] = ()
    names_closure: tuple[str, ...] = ()
    name2fixturedefs: dict[str, Any] = field(default_factory=dict)


_EMPTY_FIXTUREINFO = _EmptyFixtureInfo()


def _resolve_mode(config: pytest.Config) -> ExecutionMode:
    """Resolve and strictly validate ``asciidoctest`` execution mode."""
    mode_raw = (
        config.getoption("--asciidoctest-mode")
        or config.getini("asciidoctest_mode")
        or "explicit"
    )
    if mode_raw == "eager":
        return "eager"
    if mode_raw == "explicit":
        return "explicit"
    raise ValueError(f"Invalid asciidoctest_mode: {mode_raw!r}")


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register custom command-line and ini configuration options."""
    group = parser.getgroup("asciidoctest")
    group.addoption(
        "--asciidoctest-mode",
        action="store",
        default=None,
        choices=["explicit", "eager"],
        help="asciidoctest target selection mode: 'explicit' or 'eager'",
    )
    group.addoption(
        "--asciidoctest-split-sections",
        action="store_true",
        default=False,
        help="Split AsciiDoc document test collection into per-section/block items",
    )
    parser.addini(
        "asciidoctest_mode",
        default="explicit",
        help="asciidoctest target selection mode: 'explicit' or 'eager'",
    )
    parser.addini(
        "asciidoctest_split_sections",
        type="bool",
        default=False,
        help="Split AsciiDoc document test collection into per-section/block items",
    )


def pytest_collect_file(
    file_path: pathlib.Path, parent: pytest.Collector
) -> pytest.Collector | None:
    """Hook into file discovery to collect .adoc and .py files."""
    if file_path.suffix == ".adoc":
        return AsciiDocFile.from_parent(parent, path=file_path)
    elif file_path.suffix == ".py":
        try:
            content = file_path.read_text("utf-8")
        except (OSError, UnicodeDecodeError):
            return None
        # Quick pre-filter to catch AsciiDoc and interactive docstring example markers
        if MARKER_REGEX.search(content):
            return PythonDocstringFile.from_parent(parent, path=file_path)
        config = getattr(parent, "config", None)
        if config is not None:
            mode_raw = config.getoption("--asciidoctest-mode") or config.getini(
                "asciidoctest_mode"
            )
            if isinstance(mode_raw, str) and _resolve_mode(config) == "eager":
                return PythonDocstringFile.from_parent(parent, path=file_path)
    return None


class _AsciiDoctestItem(pytest.Item):
    """Shared base item for AsciiDoc and Python docstring test execution."""

    _fixtureinfo = _EMPTY_FIXTUREINFO

    def repr_failure(
        self,
        excinfo: pytest.ExceptionInfo[BaseException],
        style: Any = None,
    ) -> Any:
        from asciidoctest.runner import AsciiDoctestFailure

        if isinstance(excinfo.value, AsciiDoctestFailure):
            return str(excinfo.value)
        return super().repr_failure(excinfo, style=style)


class AsciiDocFile(pytest.File):
    """Custom collector for standalone .adoc files."""

    def collect(self) -> Iterable[pytest.Item | pytest.Collector]:
        from asciidoctrine import AsciiDocError

        from asciidoctest.parser import extract_blocks

        mode = _resolve_mode(self.config)
        content = self.path.read_text("utf-8")

        try:
            blocks = extract_blocks(content, mode=mode, base_dir=self.path.parent)
            if blocks:
                split_sections = self.config.getoption(
                    "--asciidoctest-split-sections"
                ) or self.config.getini("asciidoctest_split_sections")
                if split_sections:
                    for idx, block in enumerate(blocks, start=1):
                        sec_title = block.section_title
                        safe_title = (
                            re.sub(r"[^\w\-]+", "_", sec_title).strip("_") or "Section"
                        )
                        item_name = f"{safe_title}::asciidoctest_block_{idx}"
                        yield AsciiDocItem.from_parent(
                            self, name=item_name, blocks=[block]
                        )
                else:
                    yield AsciiDocItem.from_parent(
                        self, name="asciidoctest", blocks=blocks
                    )
        except (AsciiDocError, OSError, UnicodeDecodeError) as e:
            raise ValueError(f"Failed to parse AsciiDoc file {self.path}: {e}") from e


class AsciiDocItem(_AsciiDoctestItem):
    """Test execution item for standalone AsciiDoc files."""

    def __init__(
        self, name: str, parent: pytest.Collector, blocks: list[ExecutableBlock]
    ) -> None:
        super().__init__(name, parent)
        self.blocks = blocks

    def runtest(self) -> None:
        from asciidoctest.runner import run_blocks

        run_blocks(self.blocks, globs={}, fail_fast=True)

    def reportinfo(self) -> tuple[pathlib.Path | str, int | None, str]:
        lineno = self.blocks[0].line if len(self.blocks) == 1 else 0
        return self.path, lineno, f"AsciiDoc Document: {self.name}"


class PythonDocstringFile(pytest.File):
    """Custom collector for Python files with AsciiDoc-formatted docstrings."""

    def get_module(self) -> types.ModuleType:
        """Load and cache this Python file's module once across all its docstring items."""
        cached: types.ModuleType | None = getattr(self, "_loaded_module", None)
        if cached is not None:
            return cached

        from asciidoctest.module_loader import load_module_from_path

        module = load_module_from_path(self.path, keep_in_sys_modules=True)
        self._loaded_module = module
        return module

    def collect(self) -> Iterable[pytest.Item | pytest.Collector]:
        from asciidoctrine import AsciiDocError

        from asciidoctest.parser import (
            extract_docstring_tests,
            find_docstrings_in_py_file,
        )

        mode = _resolve_mode(self.config)
        try:
            docstrings = find_docstrings_in_py_file(self.path)
        except (SyntaxError, OSError, UnicodeDecodeError):
            return

        for name, lineno, docstring in docstrings:
            try:
                tests = extract_docstring_tests(docstring, mode=mode)
                if tests:
                    yield DocstringTestItem.from_parent(
                        self, name=f"{name}_docstring", lineno=lineno, blocks=tests
                    )
            except AsciiDocError as exc:
                yield DocstringTestItem.from_parent(
                    self,
                    name=f"{name}_docstring",
                    lineno=lineno,
                    blocks=[],
                    parse_error=exc,
                )


class DocstringTestItem(_AsciiDoctestItem):
    """Test execution item for Python docstring test blocks."""

    parse_error: Exception | None = None

    def __init__(
        self,
        name: str,
        parent: pytest.Collector,
        lineno: int,
        blocks: list[ExecutableBlock],
        parse_error: Exception | None = None,
    ) -> None:
        super().__init__(name, parent)
        self.lineno = lineno
        self.blocks = blocks
        self.parse_error = parse_error

    def runtest(self) -> None:
        from asciidoctest.core import TestFailureDetail
        from asciidoctest.runner import AsciiDoctestFailure, run_blocks

        if self.parse_error is not None:
            msg = (
                f"Failed to parse AsciiDoc docstring in {self.name} "
                f"(line {self.lineno}): {self.parse_error}"
            )
            detail = TestFailureDetail(
                lineno=self.lineno,
                got=str(self.parse_error),
                want="",
                name=self.name,
                message=msg,
                source=str(self.path),
            )
            raise AsciiDoctestFailure(msg, detail=detail) from self.parse_error

        try:
            parent = getattr(self, "parent", None)
            if isinstance(parent, PythonDocstringFile):
                module = parent.get_module()
            else:
                from asciidoctest.module_loader import load_module_from_path

                module = load_module_from_path(self.path)
        except ImportError:
            raise
        except Exception as e:
            raise RuntimeError(f"Error executing module {self.path}: {e}") from e

        # Run docstring tests in a copy of the module's globals dictionary
        run_blocks(self.blocks, globs=dict(module.__dict__), fail_fast=True)

    def reportinfo(self) -> tuple[pathlib.Path | str, int | None, str]:
        return self.path, self.lineno, f"Python Docstring: {self.name}"
