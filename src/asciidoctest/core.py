"""Core data models and pluggable language-runner registry for AsciiDocTest."""

import re
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar, Literal, Protocol, runtime_checkable

from asciidoctest.module_loader import (
    iter_module_docstrings as iter_module_docstrings,
)
from asciidoctest.module_loader import (
    load_module_from_path as load_module_from_path,
)
from asciidoctest.module_loader import (
    resolve_module as resolve_module,
)

__all__ = [
    "ExecutableBlock",
    "ExecutionMode",
    "INTERACTIVE_PROMPT_REGEX",
    "LanguageRunner",
    "MARKER_REGEX",
    "TestFailureDetail",
    "TestSuiteResult",
    "get_language_runners",
    "iter_module_docstrings",
    "load_module_from_path",
    "register_language_runner",
    "resolve_module",
]

ExecutionMode = Literal["explicit", "eager"]


@dataclass(frozen=True, slots=True)
class ExecutableBlock:
    """A single code block extracted from AsciiDoc content or docstrings."""

    language: str
    code: str
    line: int
    is_interactive: bool = False
    markers: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()
    attributes: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    section_title: str = "Document"
    section_id: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "attributes", MappingProxyType(dict(self.attributes)))

    def has_marker(self, marker: str, *, case_sensitive: bool = False) -> bool:
        """Return ``True`` if *marker* is present in :attr:`markers`."""
        if case_sensitive:
            return marker in self.markers
        target = marker.lower()
        return any(m.lower() == target for m in self.markers)


@dataclass(frozen=True, slots=True)
class TestFailureDetail:
    """Structured information about a single test block failure."""

    __test__: ClassVar[bool] = False

    lineno: int
    got: str
    want: str
    name: str
    message: str
    source: str | None = None


@dataclass(frozen=True, slots=True)
class TestSuiteResult:
    """Aggregate result returned by programmatic test runners."""

    __test__: ClassVar[bool] = False

    total: int
    passed: int
    failed: int
    failures: tuple[TestFailureDetail, ...] = ()

    @property
    def ok(self) -> bool:
        """Return ``True`` when no test blocks failed."""
        return self.failed == 0


@runtime_checkable
class LanguageRunner(Protocol):
    """Protocol for pluggable language execution backends."""

    def run(
        self,
        blocks: Sequence[ExecutableBlock],
        *,
        globs: dict[str, Any] | None = None,
        fail_fast: bool = False,
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
    ) -> TestSuiteResult: ...


_RUNNER_LOCK = threading.RLock()
_LANGUAGE_RUNNERS: dict[str, LanguageRunner] = {}


def register_language_runner(language: str, runner: LanguageRunner) -> None:
    """Register a :class:`LanguageRunner` for *language* (case-insensitive)."""
    normalized = language.strip().lower()
    if not normalized:
        raise ValueError("Language name must not be empty")
    with _RUNNER_LOCK:
        _LANGUAGE_RUNNERS[normalized] = runner


def get_language_runners(
    overrides: Mapping[str, LanguageRunner] | None = None,
) -> MappingProxyType[str, LanguageRunner]:
    """Return a read-only normalized snapshot of registered runners merged with *overrides*."""
    with _RUNNER_LOCK:
        merged = dict(_LANGUAGE_RUNNERS)
    if overrides:
        for lang, runner in overrides.items():
            merged[lang.strip().lower()] = runner
    return MappingProxyType(merged)


INTERACTIVE_PROMPT_REGEX = re.compile(r"^[ \t]*>>>(?:\s|$)", re.MULTILINE)
MARKER_REGEX = re.compile(
    r"^\s*(?:----|\[source|\[listing|>>>)", re.MULTILINE | re.IGNORECASE
)
