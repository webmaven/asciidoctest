import ast
import os
import pathlib

from asciidoctest.core import (
    MARKER_REGEX,
    ExecutableBlock,
    ExecutionMode,
    _extract_all_blocks,
    _extract_blocks_from_ast,
)


def _has_marker_or_attr(block: ExecutableBlock, marker: str) -> bool:
    if block.has_marker(marker):
        return True
    target = marker.lower()
    if any(r.lower() == target for r in block.roles):
        return True
    return any(k.lower() == target for k in block.attributes)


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

    The values ``"none"`` and ``"reset"`` are treated as falsy and do not create named contexts.
    """
    _FALSY_SHARED = {"true", "1", "yes", "false", "0", "no", "none", "reset"}
    shared_val = block.attributes.get("shared")
    if shared_val and str(shared_val).lower() not in _FALSY_SHARED:
        return str(shared_val)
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
    mode: ExecutionMode | None = None,
    preprocess_directives: bool = False,
    base_dir: str | os.PathLike[str] | None = None,
) -> list[ExecutableBlock]:
    """Parse AsciiDoc *source* and extract :class:`ExecutableBlock` items.

    When *mode* is ``None``, all listing blocks are returned unfiltered.
    When *mode* is ``"explicit"`` or ``"eager"``, blocks are filtered
    according to that execution mode.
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
    mode: ExecutionMode | None = None,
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


def extract_docstring_tests(
    docstring: str, *, mode: ExecutionMode = "explicit", fast_check: bool = True
) -> list[ExecutableBlock]:
    """Extract :class:`ExecutableBlock` items from a Python docstring."""
    if fast_check and not MARKER_REGEX.search(docstring):
        return []

    import asciidocstring

    try:
        doc_doc = asciidocstring.parse(docstring)
    except Exception:
        return []

    all_blocks = _extract_blocks_from_ast(doc_doc.ast)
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
