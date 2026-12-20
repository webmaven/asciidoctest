import ast
import os
import pathlib
import re
from typing import Any, Literal

from asciidoctrine import might_contain_listings, parse_ast
from asciidoctrine.nodes import Listing, Section

from asciidoctest.core import (
    INTERACTIVE_PROMPT_REGEX,
    MARKER_REGEX,
    ExecutableBlock,
    ExecutionMode,
)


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


def _extract_blocks_from_ast(ast_doc: Any) -> list[ExecutableBlock]:
    """Walk an AsciiDoc AST and extract ``ExecutableBlock`` items with section metadata."""
    blocks: list[ExecutableBlock] = []
    current_section_title = "Document"
    current_section_id = 0
    section_counter = 0

    for node in ast_doc.walk():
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
    ast_doc = parse_ast(
        content,
        preprocess_directives=preprocess_directives,
        base_dir=resolved_base_dir,
    )
    return _extract_blocks_from_ast(ast_doc)


_FALSY_ATTR_VALUES = frozenset({"false", "0", "no", "none", ""})
_NAMED_CONTEXT_EXCLUDED = _FALSY_ATTR_VALUES | frozenset({"true", "1", "yes", "reset"})


def _is_falsy_attr(value: Any) -> bool:
    if value is False or value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in _FALSY_ATTR_VALUES
    return not bool(value)


def _has_marker_or_attr(block: ExecutableBlock, marker: str) -> bool:
    target = marker.lower()
    for k, v in block.attributes.items():
        if k.lower() == target:
            return not _is_falsy_attr(v)
    if block.has_marker(marker):
        return True
    return any(r.lower() == target for r in block.roles)


def block_has_test_marker(block: ExecutableBlock) -> bool:
    """Return ``True`` if *block* carries a ``test`` marker or attribute."""
    return _has_marker_or_attr(block, "test")


def block_has_shared_marker(block: ExecutableBlock) -> bool:
    """Return ``True`` if *block* carries a ``shared`` marker or attribute."""
    return _has_marker_or_attr(block, "shared")


def block_has_reset_marker(block: ExecutableBlock) -> bool:
    """Return ``True`` if *block* carries a ``reset`` marker or attribute."""
    return _has_marker_or_attr(block, "reset")


def block_get_shared_context(block: ExecutableBlock) -> str | None:
    """
    Return the named shared context identifier if specified (e.g. ``shared="context_name"``),
    or ``None`` if it uses default shared context or is not shared.

    Falsy values (``False``, ``"false"``, ``"0"``, ``"no"``, ``"none"``), generic
    truthy flags (``True``, ``"true"``, ``"1"``, ``"yes"``), and ``"reset"`` do not
    create named contexts.
    """
    for k, shared_val in block.attributes.items():
        if k.lower() == "shared":
            if _is_falsy_attr(shared_val) or shared_val is True:
                return None
            val_str = str(shared_val).strip()
            if val_str.lower() not in _NAMED_CONTEXT_EXCLUDED:
                return val_str
            return None
    return None


def _has_explicit_markers(block: ExecutableBlock) -> bool:
    return (
        block_has_test_marker(block)
        or block_has_shared_marker(block)
        or block_has_reset_marker(block)
    )


def _select_blocks_by_mode(
    all_blocks: list[ExecutableBlock], mode: ExecutionMode | None
) -> list[ExecutableBlock]:
    if mode is None:
        return all_blocks
    if mode not in ("explicit", "eager"):
        raise ValueError(f"Invalid execution mode: {mode!r}")

    any_explicit = any(_has_explicit_markers(b) for b in all_blocks)
    if any_explicit:
        return [b for b in all_blocks if _has_explicit_markers(b)]
    return all_blocks if mode == "eager" else []


def extract_blocks(
    source: str,
    *,
    mode: ExecutionMode | None = "explicit",
    preprocess_directives: bool = False,
    base_dir: str | os.PathLike[str] | None = None,
) -> list[ExecutableBlock]:
    """Parse AsciiDoc *source* and extract :class:`ExecutableBlock` items.

    When *mode* is ``"explicit"`` (default) or ``"eager"``, blocks are filtered
    according to that execution mode.  Pass ``mode=None`` for unfiltered blocks.
    """
    all_blocks = _extract_all_blocks(
        source,
        fast_check=True,
        preprocess_directives=preprocess_directives,
        base_dir=base_dir,
    )
    return _select_blocks_by_mode(all_blocks, mode)


def extract_blocks_file(
    path: str | os.PathLike[str],
    *,
    mode: ExecutionMode | None = "explicit",
    preprocess_directives: bool = False,
) -> list[ExecutableBlock]:
    """Read an AsciiDoc file at *path* and extract :class:`ExecutableBlock` items."""
    resolved = pathlib.Path(path)
    content = resolved.read_text(encoding="utf-8")
    return extract_blocks(
        content,
        mode=mode,
        preprocess_directives=preprocess_directives,
        base_dir=resolved.parent,
    )


FOREIGN_EXAMPLE_RE = re.compile(
    r"^[ \t]*(?:examples?[ \t]*(?::{1,2}|\r?\n[ \t]*-{3,})|```|::[ \t]*$)",
    re.MULTILINE | re.IGNORECASE,
)
_NUMPY_SECTION_RE = re.compile(
    r"^[ \t]*[A-Za-z][A-Za-z ]*\r?\n[ \t]*-{3,}[ \t]*$",
    re.MULTILINE,
)
_ASCIIDOC_DELIMITER_RE = re.compile(r"^[ \t]*----[ \t]*$", re.MULTILINE)
_ASCIIDOC_ATTR_BLOCK_RE = re.compile(
    r"^\s*\[(?:source|listing|\.test|parameters\]|returns\]|raises\])",
    re.MULTILINE | re.IGNORECASE,
)


def _has_asciidoc_block_syntax(text: str) -> bool:
    """Return ``True`` when *text* contains unmistakable AsciiDoc block syntax."""
    if _ASCIIDOC_ATTR_BLOCK_RE.search(text):
        return True
    stripped = _NUMPY_SECTION_RE.sub("", text)
    return len(_ASCIIDOC_DELIMITER_RE.findall(stripped)) >= 2


def has_foreign_docstring_examples(text: str) -> bool:
    """Return ``True`` if *text* contains non-AsciiDoc docstring example markers."""
    return bool(FOREIGN_EXAMPLE_RE.search(text))


def _example_to_executable_block(ex: Any) -> ExecutableBlock:
    """Convert an ``asciidocstring.DocstringExample`` to an ``ExecutableBlock``."""
    markers = tuple(ex.markers)
    language = (ex.language or "").strip().lower()
    if not language:
        language = "python"
        for marker in markers:
            if marker.lower() in ("sh", "bash"):
                language = marker.lower()
                break

    return ExecutableBlock(
        language=language,
        code=ex.code,
        line=ex.line,
        is_interactive=bool(ex.is_interactive),
        markers=markers,
        roles=tuple(ex.roles),
        attributes=dict(ex.attributes),
        section_title=ex.section_title,
        section_id=ex.section_id,
    )


def extract_docstring_tests(
    docstring: str,
    *,
    mode: ExecutionMode | None = "explicit",
    fast_check: bool = True,
    style: Literal["asciidoc", "auto", "google", "numpy", "sphinx"] | None = None,
) -> list[ExecutableBlock]:
    """Extract :class:`ExecutableBlock` items from a Python docstring."""
    has_adoc_marker = bool(MARKER_REGEX.search(docstring))
    has_foreign_marker = has_foreign_docstring_examples(docstring)
    has_adoc_block_syntax = _has_asciidoc_block_syntax(docstring)
    if (
        fast_check
        and mode != "eager"
        and not has_adoc_marker
        and not has_foreign_marker
    ):
        return []

    import asciidocstring
    from asciidoctrine import AsciiDocError

    resolved_style: Literal["asciidoc", "auto", "google", "numpy", "sphinx"] = (
        style
        if style is not None
        else (
            "auto" if (has_foreign_marker and not has_adoc_block_syntax) else "asciidoc"
        )
    )
    try:
        doc_doc = asciidocstring.parse(docstring, style=resolved_style)
    except AsciiDocError:
        return []

    all_blocks = [_example_to_executable_block(ex) for ex in doc_doc.examples]
    return _select_blocks_by_mode(all_blocks, mode)


class _DocstringVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.docstrings: list[tuple[str, int, str]] = []
        self.scope_stack: list[str] = []

    def _get_name(self, base_name: str) -> str:
        if self.scope_stack:
            return ".".join(self.scope_stack) + "." + base_name
        return base_name

    def visit_Module(self, node: ast.Module) -> None:
        docstring = ast.get_docstring(node)
        if docstring:
            self.docstrings.append(("<module>", 1, docstring))
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        docstring = ast.get_docstring(node)
        full_name = self._get_name(node.name)
        if docstring:
            self.docstrings.append((full_name, getattr(node, "lineno", 1), docstring))
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        docstring = ast.get_docstring(node)
        full_name = self._get_name(node.name)
        if docstring:
            self.docstrings.append((full_name, getattr(node, "lineno", 1), docstring))
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        docstring = ast.get_docstring(node)
        full_name = self._get_name(node.name)
        if docstring:
            self.docstrings.append((full_name, getattr(node, "lineno", 1), docstring))
        self.scope_stack.append(node.name)
        self.generic_visit(node)
        self.scope_stack.pop()


def find_docstrings_in_py_file(
    path: str | os.PathLike[str],
) -> list[tuple[str, int, str]]:
    """Statically parse a Python file and return all docstrings with metadata."""
    p = pathlib.Path(path)
    try:
        content = p.read_text("utf-8")
        tree = ast.parse(content)
    except (SyntaxError, ValueError, OSError, UnicodeDecodeError):
        return []

    visitor = _DocstringVisitor()
    visitor.visit(tree)
    return visitor.docstrings
