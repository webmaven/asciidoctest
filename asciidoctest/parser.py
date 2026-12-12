import ast
import pathlib
from typing import Any

import asciidocstring
from asciidocstring.visitors import TestBlock, TestBlockExtractorVisitor
from asciidoctrine import parse_to_ast


class SafeTestBlockExtractorVisitor(TestBlockExtractorVisitor):
    """
    A robust subclass of TestBlockExtractorVisitor that safely handles raw strings
    or other non-Node elements encountered during generic AST traversal, and tracks
    top-level Section boundaries.
    """

    def __init__(self, target_language: str, requires_test_marker: bool):
        super().__init__(target_language, requires_test_marker)
        self._current_section_id = 0
        self._section_counter = 0
        self._current_section_title: str | None = None

    def _get_title_text(self, node: Any) -> str:
        title_text = getattr(node, "title_text", None)
        if title_text is not None:
            return str(title_text).strip()
        title = getattr(node, "title", None)
        if title is not None:
            plain = getattr(title, "plain_text", None)
            if plain is not None:
                return str(plain).strip()
            return str(title).strip()
        return ""

    def extract(self, node: Any) -> list[TestBlock]:
        self._current_section_id = 0
        self._section_counter = 0
        self._current_section_title = None
        return super().extract(node)

    def visit(self, node: Any, **kwargs: Any) -> Any:
        if isinstance(node, str) or not hasattr(node, "name"):
            return None

        if getattr(node, "name", "") == "section":
            level = getattr(node, "level", 1)
            if level <= 1:
                self._section_counter += 1
                prev_section_id = self._current_section_id
                self._current_section_id = self._section_counter
                title_text = self._get_title_text(node)
                prev_title = self._current_section_title
                self._current_section_title = (
                    title_text or f"section_{self._section_counter}"
                )
                result = super().visit(node, **kwargs)
                self._current_section_id = prev_section_id
                self._current_section_title = prev_title
                return result

        return super().visit(node, **kwargs)

    def visit_listing(self, node: Any) -> None:
        count_before = len(self.extracted_tests)
        super().visit_listing(node)
        if len(self.extracted_tests) > count_before:
            for block in self.extracted_tests[count_before:]:
                if getattr(block, "attributes", None) is None:
                    block.attributes = {}
                block.attributes["__section_id__"] = self._current_section_id
                block.attributes["__section_title__"] = (
                    self._current_section_title or "Document"
                )
                block.node = node  # type: ignore[attr-defined]
                if hasattr(node, "has_marker"):
                    block.has_marker = node.has_marker  # type: ignore[attr-defined]
                if hasattr(node, "markers"):
                    block.markers = node.markers  # type: ignore[attr-defined]
                if hasattr(node, "has_role"):
                    block.has_role = node.has_role  # type: ignore[attr-defined]
                if hasattr(node, "roles"):
                    block.roles = node.roles  # type: ignore[attr-defined]
                if hasattr(node, "stripped_code"):
                    block.stripped_code = node.stripped_code  # type: ignore[attr-defined]
                if hasattr(node, "plain_text"):
                    block.plain_text = node.plain_text  # type: ignore[attr-defined]


def _marker_present(block: Any, marker: str) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it carries the given marker, case-insensitively.
    """
    has_marker_fn = getattr(block, "has_marker", None)
    if callable(has_marker_fn) and has_marker_fn(marker, case_sensitive=False):
        return True

    node = getattr(block, "node", None)
    if (
        node is not None
        and hasattr(node, "has_marker")
        and node.has_marker(marker, case_sensitive=False)
    ):
        return True

    has_role_fn = getattr(block, "has_role", None)
    if callable(has_role_fn):
        try:
            if has_role_fn(marker, include_positional=True):
                return True
        except TypeError:
            if (
                has_role_fn(marker)
                or has_role_fn(marker.lower())
                or has_role_fn(marker.upper())
                or has_role_fn(marker.capitalize())
            ):
                return True

    roles = getattr(block, "roles", None)
    if roles is not None and isinstance(roles, (tuple, list, set)):
        wanted = marker.lower()
        if any(isinstance(r, str) and r.lower() == wanted for r in roles):
            return True

    attrs = getattr(block, "attributes", {}) or {}
    wanted = marker.lower()
    for key, value in attrs.items():
        if not isinstance(key, str):
            continue
        # marker as attribute key, e.g. `reset=true`
        if key.lower() == wanted:
            return True
        # marker inside an attribute value: whole-word match or a
        # positional-style list such as ["source", "python", "Reset"]
        values = value if isinstance(value, (list, tuple)) else [value]
        for item in values:
            if isinstance(item, str):
                tokens = item.lower().split()
                if item.lower() == wanted or wanted in tokens:
                    return True
            elif item is True and key.lower() == wanted:
                return True
    return False


def block_has_test_marker(block: Any) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it has been explicitly marked as a 'test' block.
    Matching is case-insensitive, so ``[source,python,TEST]`` counts too.
    """
    return _marker_present(block, "test")


def block_has_shared_marker(block: Any) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it has been explicitly marked as a 'shared' block.
    Matching is case-insensitive, so ``[source,python,Shared]`` counts too.
    """
    return _marker_present(block, "shared")


def block_has_reset_marker(block: Any) -> bool:
    """
    Inspects a block's attributes, roles, and positional parameters
    to determine if it has been marked with a 'reset' directive.
    Matching is case-insensitive, so ``[source,python,Reset]`` counts too.
    """
    return _marker_present(block, "reset")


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
) -> list[TestBlock]:
    """
    Parses AsciiDoc source string and extracts python test blocks under
    a unified, symmetric safety-first design.

    Rule 1 (Default): If no attributes/markers are specified, the listing is skipped
                      (unless in 'eager' mode, which behaves like 'test').
    Rule 2 ('test'): Executable but completely isolated ({}) and ephemeral.
    Rule 3 ('shared'): Executable and completely read-write and persistent.
    Rule 4 ('shared, test'): Executable with an ephemeral copy of shared state.

    Constraint: 'eager' mode DOES NOT work if ANY block in the document has
                explicit attributes or roles of either 'test' or 'shared'.
    """
    try:
        ast = parse_to_ast(content, preprocess_directives=preprocess_directives)
    except Exception as e:
        raise ValueError(f"AsciiDoc Parse Error: {e}") from e

    # Always extract all blocks to inspect their explicit attributes/roles
    visitor = SafeTestBlockExtractorVisitor(
        target_language="python", requires_test_marker=False
    )
    all_blocks = visitor.extract(ast)

    # Helper to check if a block has explicit 'test', 'shared', or 'reset' markers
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
    align_block_line_numbers(content, result)
    return result


def align_block_line_numbers(content: str, blocks: list[Any]) -> None:
    """
    Rewrite each block's ``line_number`` to the true document line of its
    first non-blank line of code.

    ``block.line_number`` as emitted by the parser points at the block's
    first metadata line (the attribute line when one is present, otherwise
    the block delimiter), so the number of lines between it and the first
    line of content varies with the block's header.  Since tracebacks and
    doctest output must reference real document lines, we locate the first
    non-blank content line in the raw source and store that instead.

    Note: when ``preprocess_directives`` is enabled, include processing may
    shift lines, in which case aligned numbers are best-effort.
    """
    doc_lines = content.splitlines()
    for block in blocks:
        code = str(getattr(block, "content", "") or "")
        code_lines = code.split("\n")
        # Leading blank lines are inert in Python; drop them so the stored
        # line_number points at executable content.
        while code_lines and not code_lines[0].strip():
            code_lines.pop(0)
        if not code_lines:
            continue
        block.content = "\n".join(code_lines)
        first = code_lines[0].strip()
        start = int(getattr(block, "line_number", 1) or 1)
        for idx in range(max(start, 1) - 1, len(doc_lines)):
            if doc_lines[idx].strip() == first:
                block.line_number = idx + 1
                break


def extract_docstring_tests(docstring: str, mode: str = "explicit") -> list[Any]:
    """
    Parses a Python docstring and extracts its test blocks, honoring
    the exact same eager-mode safety-first constraints as parse_adoc_tests.
    """
    try:
        doc_doc = asciidocstring.parse(docstring)
    except Exception:
        return []

    visitor = SafeTestBlockExtractorVisitor(
        target_language="python", requires_test_marker=False
    )
    all_blocks = visitor.extract(doc_doc.ast)

    # Helper to check if a block has explicit 'test', 'shared', or 'reset' markers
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
    align_block_line_numbers(docstring, result)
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
