import hashlib
import importlib
import importlib.util
import inspect
import re
import sys
import types
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, TypedDict

from asciidoctrine import parse_to_ast
from asciidoctrine.nodes import Listing, Section


@dataclass(frozen=True)
class ExecutableBlock:
    language: str
    code: str
    line: int
    is_interactive: bool = False
    _markers: list[str] | None = None
    _roles: list[str] | None = None
    _attributes: dict[str, Any] | None = None

    @property
    def content(self) -> str:
        return self.code

    @property
    def line_number(self) -> int:
        return self.line

    @property
    def attributes(self) -> dict[str, Any]:
        return self._attributes or {}

    @property
    def markers(self) -> list[str]:
        return self._markers or []

    @property
    def roles(self) -> list[str]:
        return self._roles or []

    def has_marker(self, marker: str, case_sensitive: bool = False) -> bool:
        search_target = marker if case_sensitive else marker.lower()

        # Check markers
        for x in self.markers:
            if (x if case_sensitive else x.lower()) == search_target:
                return True

        # Check roles
        for x in self.roles:
            if (x if case_sensitive else x.lower()) == search_target:
                return True

        # Check attributes
        for k, _ in self.attributes.items():
            if (k if case_sensitive else k.lower()) == search_target:
                return True

        # Check positional
        positional = self.attributes.get("positional", [])
        if isinstance(positional, list):
            for p in positional:
                if (str(p) if case_sensitive else str(p).lower()) == search_target:
                    return True

        # Check role attribute string
        role = self.attributes.get("role")
        if isinstance(role, str):
            for r in role.split():
                if (r if case_sensitive else r.lower()) == search_target:
                    return True

        return False


class TestFailureDetail(TypedDict):
    """Structured information about a single test block failure."""

    lineno: int
    got: str
    want: str
    name: str
    message: str


class LanguageRunner(Protocol):
    def run(
        self,
        blocks: list[ExecutableBlock],
        context_factory: Callable[
            [ExecutableBlock], AbstractContextManager[dict[str, Any]]
        ]
        | None = None,
    ) -> list[TestFailureDetail]: ...


LANGUAGE_RUNNERS: dict[str, LanguageRunner] = {}


def register_language_runner(language: str, runner: LanguageRunner) -> None:
    LANGUAGE_RUNNERS[language] = runner


def _listing_to_executable_block(
    node: Listing, extra_attrs: dict[str, Any] | None = None
) -> ExecutableBlock:
    """Convert an ``asciidoctrine.nodes.Listing`` AST node to an ``ExecutableBlock``."""
    markers = node.markers
    language = (node.language or "").strip().lower()
    if not language:
        language = "python"
        for marker in markers:
            if marker.lower() in ("sh", "bash"):
                language = marker.lower()
                break

    code = node.stripped_code or node.plain_text

    is_interactive = ">>>" in code

    attrs = dict(node.attributes)
    if extra_attrs:
        attrs.update(extra_attrs)

    return ExecutableBlock(
        language=language,
        code=code,
        line=node.code_line,
        is_interactive=is_interactive,
        _markers=list(markers),
        _roles=list(node.roles),
        _attributes=attrs,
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
                    extra_attrs={
                        "__section_title__": current_section_title,
                        "__section_id__": current_section_id,
                    },
                )
            )

    return blocks


def extract_test_blocks_from_text(
    content: str,
    *,
    fast_check: bool = True,
    preprocess_directives: bool = False,
    base_dir: str | None = None,
) -> list[ExecutableBlock]:
    """Parse AsciiDoc text and extract ``ExecutableBlock`` items."""
    if (
        fast_check
        and not (preprocess_directives and "include::" in content)
        and not MARKER_REGEX.search(content)
    ):
        return []

    ast = parse_to_ast(
        content, preprocess_directives=preprocess_directives, base_dir=base_dir
    )
    return _extract_blocks_from_ast(ast)


def extract_test_blocks(
    path: Path, fast_check: bool = True, preprocess_directives: bool = False
) -> list[ExecutableBlock]:
    content = path.read_text(encoding="utf-8")
    return extract_test_blocks_from_text(
        content,
        fast_check=fast_check,
        preprocess_directives=preprocess_directives,
        base_dir=str(path.parent),
    )


_MISSING = object()


def load_module_from_path(path: Path) -> Any:
    """Load a Python module from *path*, supporting nested packages and relative imports."""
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
    finally:
        if sys.path[0] == str(current):
            sys.path.pop(0)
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
