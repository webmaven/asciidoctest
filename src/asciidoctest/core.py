import hashlib
import importlib
import importlib.util
import inspect
import os
import re
import sys
import threading
import types
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, ClassVar, Literal, Protocol, runtime_checkable

from asciidoctrine import might_contain_listings, parse_ast
from asciidoctrine.nodes import Listing, Section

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
_MODULE_LOAD_LOCK = threading.RLock()
LANGUAGE_RUNNERS: dict[str, LanguageRunner] = {}


def register_language_runner(language: str, runner: LanguageRunner) -> None:
    """Register a :class:`LanguageRunner` for *language* (case-insensitive)."""
    normalized = language.strip().lower()
    if not normalized:
        raise ValueError("Language name must not be empty")
    with _RUNNER_LOCK:
        LANGUAGE_RUNNERS[normalized] = runner


def get_language_runners(
    overrides: Mapping[str, LanguageRunner] | None = None,
) -> dict[str, LanguageRunner]:
    """Return a normalized snapshot of registered runners merged with *overrides*."""
    with _RUNNER_LOCK:
        merged = dict(LANGUAGE_RUNNERS)
    if overrides:
        for lang, runner in overrides.items():
            merged[lang.strip().lower()] = runner
    return merged


INTERACTIVE_PROMPT_REGEX = re.compile(r"^[ \t]*>>>(?:\s|$)", re.MULTILINE)


def _listing_to_executable_block(
    node: Listing,
    *,
    section_title: str = "Document",
    section_id: int = 0,
) -> ExecutableBlock:
    """Convert an ``asciidoctrine.nodes.Listing`` AST node to an ``ExecutableBlock``."""
    markers = tuple(node.markers)
    language = (node.language or "").strip().lower()
    if not language:
        language = "python"
        for marker in markers:
            if marker.lower() in ("sh", "bash"):
                language = marker.lower()
                break

    code = node.stripped_code or node.plain_text

    is_interactive = bool(INTERACTIVE_PROMPT_REGEX.search(code))

    return ExecutableBlock(
        language=language,
        code=code,
        line=node.code_line,
        is_interactive=is_interactive,
        markers=markers,
        roles=tuple(node.roles),
        attributes=dict(node.attributes),
        section_title=section_title,
        section_id=section_id,
    )


MARKER_REGEX = re.compile(
    r"^\s*(?:----|\[source|\[listing|>>>)", re.MULTILINE | re.IGNORECASE
)


def _extract_blocks_from_ast(ast: Any) -> list[ExecutableBlock]:
    """Walk an AsciiDoc AST and extract ``ExecutableBlock`` items with section metadata."""
    blocks: list[ExecutableBlock] = []
    current_section_title = "Document"
    current_section_id = 0
    section_counter = 0

    for node in ast.walk():
        if isinstance(node, Section):
            if node.level <= 1:
                section_counter += 1
                current_section_id = section_counter
                current_section_title = node.title_text or f"section_{section_counter}"

        if isinstance(node, Listing):
            blocks.append(
                _listing_to_executable_block(
                    node,
                    section_title=current_section_title,
                    section_id=current_section_id,
                )
            )

    return blocks


def _extract_all_blocks(
    content: str,
    *,
    fast_check: bool = True,
    preprocess_directives: bool = False,
    base_dir: str | os.PathLike[str] | None = None,
) -> list[ExecutableBlock]:
    """Parse AsciiDoc text and extract all ``ExecutableBlock`` items."""
    if (
        fast_check
        and not (preprocess_directives and "include::" in content)
        and not might_contain_listings(content)
    ):
        return []

    resolved_base_dir = os.fspath(base_dir) if base_dir is not None else None
    ast = parse_ast(
        content,
        preprocess_directives=preprocess_directives,
        base_dir=resolved_base_dir,
    )
    return _extract_blocks_from_ast(ast)


_MISSING = object()


def load_module_from_path(
    path: str | os.PathLike[str],
    *,
    keep_in_sys_modules: bool = False,
) -> types.ModuleType:
    """Load a Python module from *path*, supporting nested packages and relative imports.

    When *keep_in_sys_modules* is ``True``, the loaded module remains registered
    in ``sys.modules`` (for callers that reuse the module across multiple docstring
    items whose functions reference module globals/classes); ``sys.path`` is always
    restored.
    """
    resolved_path = Path(path).resolve()

    pkg_parts: list[str] = []
    current = resolved_path.parent
    while (current / "__init__.py").exists():
        pkg_parts.insert(0, current.name)
        current = current.parent

    if resolved_path.name != "__init__.py":
        pkg_parts.append(resolved_path.stem)

    is_standalone = len(pkg_parts) <= 1 and resolved_path.name != "__init__.py"
    if is_standalone:
        path_hash = hashlib.sha256(str(resolved_path).encode("utf-8")).hexdigest()[:12]
        module_name = f"_asciidoctest_{resolved_path.stem}_{path_hash}"
    else:
        module_name = ".".join(pkg_parts)

    spec = importlib.util.spec_from_file_location(module_name, resolved_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load spec for {resolved_path}")

    with _MODULE_LOAD_LOCK:
        saved_modules: dict[str, Any] = {}

        # Register parent packages in sys.modules, isolating against stale entries
        if not is_standalone:
            parent_module_name = ""
            for part in pkg_parts[:-1]:
                parent_module_name = (
                    f"{parent_module_name}.{part}" if parent_module_name else part
                )
                parent_dir = current
                for p in parent_module_name.split("."):
                    parent_dir = parent_dir / p
                expected_init = (parent_dir / "__init__.py").resolve()

                existing = sys.modules.get(parent_module_name, _MISSING)
                existing_file = (
                    getattr(existing, "__file__", None)
                    if existing is not _MISSING
                    else None
                )
                if existing is _MISSING or (
                    not existing_file or Path(existing_file).resolve() != expected_init
                ):
                    saved_modules[parent_module_name] = existing
                    parent_spec = importlib.util.spec_from_file_location(
                        parent_module_name, expected_init
                    )
                    if parent_spec and parent_spec.loader:
                        parent_mod = importlib.util.module_from_spec(parent_spec)
                        sys.modules[parent_module_name] = parent_mod
                        parent_spec.loader.exec_module(parent_mod)

        saved_modules[module_name] = sys.modules.get(module_name, _MISSING)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module

        # Insert package root into sys.path so relative imports work
        sys.path.insert(0, str(current))
        try:
            spec.loader.exec_module(module)
        except BaseException:
            for name, prev in saved_modules.items():
                if prev is _MISSING:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = prev
            raise
        finally:
            if sys.path and sys.path[0] == str(current):
                sys.path.pop(0)
            if not keep_in_sys_modules:
                for name, prev in saved_modules.items():
                    if prev is _MISSING:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = prev

    return module


def resolve_module(module: str | types.ModuleType) -> types.ModuleType:
    """Resolve a module name or ``ModuleType`` object using ``sys.modules`` / ``importlib``."""
    if isinstance(module, types.ModuleType):
        return module
    if module in sys.modules:
        return sys.modules[module]
    return importlib.import_module(module)


def iter_module_docstrings(mod: types.ModuleType) -> Iterator[tuple[str, str]]:
    """Yield ``(qualified_name, docstring)`` pairs for *mod* and its own classes/routines."""
    discovered: set[int] = set()

    def check_obj(name: str, obj: Any) -> str | None:
        if id(obj) in discovered:
            return None
        discovered.add(id(obj))
        return inspect.getdoc(obj)

    if doc := check_obj(mod.__name__, mod):
        yield mod.__name__, doc

    def walk_class(cls: type, prefix: str) -> Iterator[tuple[str, str]]:
        if doc := check_obj(prefix, cls):
            yield prefix, doc
        for sub_name, sub_member in inspect.getmembers(cls):
            if inspect.isclass(sub_member):
                if getattr(sub_member, "__module__", None) == mod.__name__:
                    yield from walk_class(sub_member, f"{prefix}.{sub_name}")
            elif inspect.isroutine(sub_member):
                if doc := check_obj(f"{prefix}.{sub_name}", sub_member):
                    yield f"{prefix}.{sub_name}", doc

    for attr_name, member in inspect.getmembers(mod):
        if hasattr(member, "__module__") and member.__module__ != mod.__name__:
            continue
        if inspect.isclass(member):
            yield from walk_class(member, f"{mod.__name__}.{attr_name}")
        elif inspect.isroutine(member):
            if doc := check_obj(f"{mod.__name__}.{attr_name}", member):
                yield f"{mod.__name__}.{attr_name}", doc
