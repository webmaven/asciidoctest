import textwrap

from asciidoctest.core import ExecutableBlock
from asciidoctest.parser import block_get_shared_context, extract_blocks
from asciidoctest.runner import run_blocks


def MockBlock(content, is_interactive=False, line_number=1, attributes=None):
    attrs = attributes or {}
    return ExecutableBlock(
        language="python",
        code=content,
        line=line_number,
        is_interactive=is_interactive,
        attributes=attrs,
    )


def test_section_boundary_resets_shared_state():
    content = textwrap.dedent("""\
        = API Documentation

        == class ClassA

        [source,python,shared]
        ----
        client = "Client A Instance"
        ----

        [source,python,shared]
        ----
        assert client == "Client A Instance"
        ----

        == class ClassB

        [source,python,shared]
        ----
        # Crossing the Section boundary from ClassA to ClassB should reset shared_globals
        assert 'client' not in globals()
        client = "Client B Instance"
        ----

        [source,python,shared]
        ----
        assert client == "Client B Instance"
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 4
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)


def test_nested_sections_retain_shared_state():
    content = textwrap.dedent("""\
        = API Documentation

        == class ClassA

        [source,python,shared]
        ----
        client = "Client A"
        ----

        === method foo

        [source,python,shared]
        ----
        assert client == "Client A"
        client = "Client A Modified"
        ----

        === method bar

        [source,python,shared]
        ----
        assert client == "Client A Modified"
        ----

        == class ClassB

        [source,python,shared]
        ----
        assert 'client' not in globals()
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 4
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)


def test_section_scoping_with_named_contexts():
    content = textwrap.dedent("""\
        = API Documentation

        == Section 1

        [source,python,shared="my_ctx"]
        ----
        data = [1, 2, 3]
        ----

        == Section 2

        [source,python,shared="my_ctx"]
        ----
        assert 'data' not in globals()
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 2
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)


def test_section_id_annotation():
    content = textwrap.dedent("""\
        = API Documentation

        [source,python,test]
        ----
        x = 1
        ----

        == Section A

        [source,python,test]
        ----
        y = 2
        ----

        === Sub-section A1

        [source,python,test]
        ----
        z = 3
        ----

        == Section B

        [source,python,test]
        ----
        w = 4
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 4
    for block in blocks:
        assert "__section_id__" not in block.attributes
        assert "__section_title__" not in block.attributes
    # Block before any section has section_id 0
    assert blocks[0].section_id == 0
    assert blocks[0].section_title == "Document"
    # Block in Section A has section_id 1
    assert blocks[1].section_id == 1
    assert blocks[1].section_title == "Section A"
    # Block in Sub-section A1 is inside Section A (level 2 <= 1 is False) -> section_id 1
    assert blocks[2].section_id == 1
    assert blocks[2].section_title == "Section A"
    # Block in Section B has section_id 2
    assert blocks[3].section_id == 2
    assert blocks[3].section_title == "Section B"


def test_falsy_shared_context_values():
    assert (
        block_get_shared_context(MockBlock("", attributes={"shared": "false"})) is None
    )
    assert block_get_shared_context(MockBlock("", attributes={"shared": "0"})) is None
    assert block_get_shared_context(MockBlock("", attributes={"shared": "no"})) is None
    assert (
        block_get_shared_context(MockBlock("", attributes={"shared": "true"})) is None
    )
    assert block_get_shared_context(MockBlock("", attributes={"shared": "1"})) is None
    assert (
        block_get_shared_context(MockBlock("", attributes={"shared": "custom_name"}))
        == "custom_name"
    )
