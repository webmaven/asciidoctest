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
