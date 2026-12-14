import ast
import pathlib
from typing import Any

from asciidoctest.core import (
    MARKER_REGEX,
    _extract_blocks_from_ast,
    extract_test_blocks_from_text,
)


def block_has_test_marker(block: Any) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it carries the given marker, case-insensitively.
    """
    return bool(block.has_marker("test", case_sensitive=False))


def block_has_shared_marker(block: Any) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it has been explicitly marked as a 'shared' block.
    Matching is case-insensitive, so ``[source,python,Shared]`` counts too.
    """
    return bool(block.has_marker("shared", case_sensitive=False))


def block_has_reset_marker(block: Any) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it has been marked with a 'reset' directive.
    Matching is case-insensitive, so ``[source,python,Reset]`` counts too.
    """
    return bool(block.has_marker("reset", case_sensitive=False))


def block_get_shared_context(block: Any) -> str | None:
    """
    Returns the named shared context identifier if specified (e.g. shared="context_name"),
    or None if it uses default shared context or is not shared.

    The values "none" and "reset" are treated as falsy and do not create named contexts,
    consistent with the CHANGELOG documentation.
    """
    _FALSY_SHARED = {"true", "1", "yes", "false", "0", "no", "none", "reset"}
    attrs = getattr(block, "attributes", {}) or {}
    shared_val = attrs.get("shared")
    if shared_val and str(shared_val).lower() not in _FALSY_SHARED:
        return str(shared_val)
    return None


def parse_adoc_tests(
    content: str, mode: str = "explicit", preprocess_directives: bool = False
) -> list[Any]:
    all_blocks = extract_test_blocks_from_text(
        content, fast_check=False, preprocess_directives=preprocess_directives
    )

    def has_explicit_markers(block: Any) -> bool:
        return (
            block_has_test_marker(block)
            or block_has_shared_marker(block)
            or block_has_reset_marker(block)
        )

    any_explicit = any(has_explicit_markers(b) for b in all_blocks)

    result = (
        [b for b in all_blocks if has_explicit_markers(b)]
        if any_explicit
        else (all_blocks if mode == "eager" else [])
    )
    return result


def extract_docstring_tests(
    docstring: str, mode: str = "explicit", fast_check: bool = True
) -> list[Any]:
    if fast_check and not MARKER_REGEX.search(docstring):
        return []

    import asciidocstring

    try:
        doc_doc = asciidocstring.parse(docstring)
    except Exception:
        return []

    all_blocks = _extract_blocks_from_ast(doc_doc.ast)

    def has_explicit_markers(block: Any) -> bool:
        return (
            block_has_test_marker(block)
            or block_has_shared_marker(block)
            or block_has_reset_marker(block)
        )

    any_explicit = any(has_explicit_markers(b) for b in all_blocks)

    result = (
        [b for b in all_blocks if has_explicit_markers(b)]
        if any_explicit
        else (all_blocks if mode == "eager" else [])
    )
    return result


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
    path: str | pathlib.Path,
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
