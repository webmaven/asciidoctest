"""Regression tests for issue #9: marker detection must be case-insensitive."""

from asciidoctest.parser import (
    block_has_reset_marker,
    block_has_shared_marker,
    block_has_test_marker,
)

try:
    from tests.test_scoping import MockBlock
except ImportError:
    from test_scoping import MockBlock


def test_uppercase_positional_marker_detected():
    b = MockBlock("pass", attributes={"positional": ["source", "python", "TEST"]})
    assert block_has_test_marker(b) is True


def test_mixedcase_role_detected():
    b = MockBlock("pass", attributes={"role": "custom Reset other"})
    assert block_has_reset_marker(b) is True


def test_uppercase_shared_role_detected():
    b = MockBlock("pass", attributes={"role": "SHARED"})
    assert block_has_shared_marker(b) is True


def test_lowercase_default_still_works():
    b = MockBlock("pass", attributes={"role": "reset"})
    assert block_has_reset_marker(b) is True


def test_partial_word_not_matched():
    b = MockBlock("pass", attributes={"role": "testing"})
    assert block_has_test_marker(b) is False


def test_unmarked_block_still_negative():
    b = MockBlock("pass", attributes={})
    assert block_has_test_marker(b) is False
    assert block_has_shared_marker(b) is False
    assert block_has_reset_marker(b) is False


def test_node_has_role_and_roles_detected():
    class NodeWithRole:
        def __init__(self, roles):
            self.roles = tuple(roles)

        def has_role(self, role: str) -> bool:
            return role in self.roles

    node_test = NodeWithRole(["custom", "test"])
    assert block_has_test_marker(node_test) is True
    assert block_has_shared_marker(node_test) is False

    node_shared = NodeWithRole(["shared"])
    assert block_has_shared_marker(node_shared) is True

    node_reset = NodeWithRole(["reset"])
    assert block_has_reset_marker(node_reset) is True


def test_asciidoctrine_node_has_role_and_title_text():
    from asciidoctrine.nodes import Listing, Section, Text

    from asciidoctest.parser import SafeTestBlockExtractorVisitor, parse_adoc_tests

    sec = Section(level=1, title=[Text("API Overview")])
    assert sec.title_text == "API Overview"

    visitor = SafeTestBlockExtractorVisitor(
        target_language="python", requires_test_marker=False
    )
    assert visitor._get_title_text(sec) == "API Overview"

    listing = Listing(attributes={"role": "test"})
    assert listing.has_role("test") is True
    assert block_has_test_marker(listing) is True

    # End-to-end parse verifying title_text attachment
    doc = (
        "= Doc Title\n\n"
        "== Component Section\n\n"
        "[source,python,test]\n"
        "----\n"
        "x = 10\n"
        "----\n"
    )
    blocks = parse_adoc_tests(doc)
    assert len(blocks) == 1
    assert blocks[0].attributes["__section_title__"] == "Component Section"


def test_combined_style_role_shorthand_markers():
    """Verify combined style-role shorthand [source.test,python] produces valid markers and extraction."""
    from asciidoctest.parser import (
        block_has_reset_marker,
        block_has_shared_marker,
        block_has_test_marker,
        parse_adoc_tests,
    )

    doc = (
        "= Combined Shorthand\n\n"
        "[source.test,python]\n"
        "----\n"
        "a = 10\n"
        "----\n\n"
        "[source.shared,python]\n"
        "----\n"
        "b = 20\n"
        "----\n\n"
        "[source.reset,python]\n"
        "----\n"
        "c = 30\n"
        "----\n\n"
        "[source.test#custom-id,python]\n"
        "----\n"
        "d = 40\n"
        "----\n"
    )
    blocks = parse_adoc_tests(doc)
    assert len(blocks) == 4

    assert block_has_test_marker(blocks[0]) is True
    assert block_has_shared_marker(blocks[0]) is False
    assert blocks[0].has_marker("test") is True
    assert blocks[0].has_marker("source") is True
    assert blocks[0].has_marker("python") is True

    assert block_has_shared_marker(blocks[1]) is True
    assert block_has_test_marker(blocks[1]) is False
    assert blocks[1].has_marker("shared") is True

    assert block_has_reset_marker(blocks[2]) is True
    assert blocks[2].has_marker("reset") is True

    assert block_has_test_marker(blocks[3]) is True
    assert blocks[3].has_marker("test") is True


def test_extracted_block_has_marker_and_stripped_code():
    """Verify extracted TestBlock exposes has_marker, markers, stripped_code, and plain_text."""
    from asciidoctest.parser import parse_adoc_tests

    doc = (
        "= Document\n\n"
        "[source.test,python]\n"
        "----\n"
        "result = 42  # <1>\n"
        "assert result == 42\n"
        "----\n"
        "<1> callout text\n"
    )
    blocks = parse_adoc_tests(doc)
    assert len(blocks) == 1
    block = blocks[0]

    assert hasattr(block, "has_marker")
    assert block.has_marker("test") is True
    assert block.has_marker("TEST") is True
    assert block.has_marker("source") is True

    assert hasattr(block, "markers")
    assert "test" in block.markers
    assert "source" in block.markers

    assert hasattr(block, "stripped_code")
    assert "<1>" not in block.stripped_code
    assert "assert result == 42" in block.stripped_code

    assert hasattr(block, "plain_text")
    assert "assert result == 42" in block.plain_text


def test_combined_style_role_case_insensitivity():
    """Verify combined style-role shorthand matches case-insensitively."""
    from asciidoctest.parser import (
        block_has_reset_marker,
        block_has_shared_marker,
        block_has_test_marker,
        parse_adoc_tests,
    )

    doc = (
        "= Case Test\n\n"
        "[source.TEST,python]\n"
        "----\n"
        "x = 1\n"
        "----\n\n"
        "[source.Shared,python]\n"
        "----\n"
        "y = 2\n"
        "----\n\n"
        "[source.RESET,python]\n"
        "----\n"
        "z = 3\n"
        "----\n"
    )
    blocks = parse_adoc_tests(doc)
    assert len(blocks) == 3
    assert block_has_test_marker(blocks[0]) is True
    assert block_has_shared_marker(blocks[1]) is True
    assert block_has_reset_marker(blocks[2]) is True
