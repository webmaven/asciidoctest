import textwrap

from asciidoctest.core import ExecutableBlock
from asciidoctest.parser import (
    block_get_shared_context,
    block_has_reset_marker,
    block_has_shared_marker,
    block_has_test_marker,
    extract_blocks,
)
from asciidoctest.runner import run_blocks


def MockBlock(
    content,
    is_interactive=False,
    line_number=1,
    attributes=None,
    markers=(),
    roles=(),
):
    attrs = attributes or {}
    return ExecutableBlock(
        language="python",
        code=content,
        line=line_number,
        is_interactive=is_interactive,
        markers=tuple(markers),
        roles=tuple(roles),
        attributes=attrs,
    )


def test_explicit_reset_marker():
    blocks = [
        MockBlock("a = 10", attributes={"shared": "true"}),
        MockBlock("assert a == 10", attributes={"shared": "true"}),
        MockBlock("b = 20", attributes={"reset": "true", "shared": "true"}),
        MockBlock(
            "assert 'a' not in globals() and b == 20", attributes={"shared": "true"}
        ),
    ]
    shared_globals = {}
    result = run_blocks(blocks, globs=shared_globals, fail_fast=True)
    assert result.passed == 4
    assert shared_globals == {}


def test_named_context_scopes():
    blocks = [
        MockBlock("x = 100", attributes={"shared": "ctx_a"}),
        MockBlock("y = 200", attributes={"shared": "ctx_b"}),
        MockBlock(
            "assert x == 100 and 'y' not in globals()", attributes={"shared": "ctx_a"}
        ),
        MockBlock(
            "assert y == 200 and 'x' not in globals()", attributes={"shared": "ctx_b"}
        ),
        MockBlock(
            "assert 'x' not in globals() and 'y' not in globals()",
            attributes={"shared": "true"},
        ),
    ]
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)


def test_named_context_ephemeral_test():
    blocks = [
        MockBlock("val = 'persistent'", attributes={"shared": "db_ctx"}),
        MockBlock(
            "assert val == 'persistent'\nval = 'mutated'\n",
            attributes={"shared": "db_ctx", "test": "true"},
        ),
        MockBlock("assert val == 'persistent'", attributes={"shared": "db_ctx"}),
    ]
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)


def test_parse_named_context_and_reset_from_adoc():
    content = textwrap.dedent("""\
        = Document

        [source,python,shared="auth_flow"]
        ----
        token = "secret123"
        ----

        [source,python,shared="auth_flow"]
        ----
        assert token == "secret123"
        ----

        [source,python,reset]
        ----
        z = 99
        ----
        """)
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 3
    assert block_get_shared_context(blocks[0]) == "auth_flow"
    assert block_has_reset_marker(blocks[2]) is True


def test_interactive_named_context_and_reset():
    blocks = [
        MockBlock(
            ">>> val = 42\n>>> val\n42",
            is_interactive=True,
            attributes={"shared": "interactive_ctx"},
        ),
        MockBlock(
            ">>> val + 1\n43",
            is_interactive=True,
            attributes={"shared": "interactive_ctx"},
        ),
        MockBlock(
            ">>> val = 100\n>>> val\n100",
            is_interactive=True,
            attributes={"reset": "true", "shared": "interactive_ctx"},
        ),
        MockBlock(
            ">>> val\n100",
            is_interactive=True,
            attributes={"shared": "interactive_ctx"},
        ),
    ]
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)
    assert "val" not in shared_globals


def test_reset_marker_variations():
    b_role = MockBlock("pass", roles=("reset",))
    b_multi_role = MockBlock("pass", roles=("custom", "reset", "other"))
    b_pos = MockBlock("pass", markers=("source", "python", "reset"))
    b_attr = MockBlock("pass", attributes={"reset": "true"})
    b_plain = MockBlock("pass", attributes={})

    assert block_has_reset_marker(b_role) is True
    assert block_has_reset_marker(b_multi_role) is True
    assert block_has_reset_marker(b_pos) is True
    assert block_has_reset_marker(b_attr) is True
    assert block_has_reset_marker(b_plain) is False


def test_shared_none_is_not_a_named_context():
    """shared="none" must not create a context called "none" — it should return None."""
    b = MockBlock("pass", attributes={"shared": "none"})
    assert block_get_shared_context(b) is None


def test_shared_reset_is_not_a_named_context():
    """shared="reset" must not create a context called "reset" — it should return None."""
    b = MockBlock("pass", attributes={"shared": "reset"})
    assert block_get_shared_context(b) is None


def test_shared_none_uppercase_is_not_a_named_context():
    """shared="None" (mixed case) must also return None."""
    b = MockBlock("pass", attributes={"shared": "None"})
    assert block_get_shared_context(b) is None


def test_shared_none_does_not_enable_shared_marker():
    """Falsy marker attributes (False, 'false', '0', 'no', 'none') do not enable markers."""
    for falsy in (False, "false", "FALSE", "0", "no", "none", "None"):
        b_shared = MockBlock("pass", attributes={"shared": falsy})
        b_test = MockBlock("pass", attributes={"test": falsy})
        b_reset = MockBlock("pass", attributes={"reset": falsy})
        assert block_has_shared_marker(b_shared) is False
        assert block_get_shared_context(b_shared) is None
        assert block_has_test_marker(b_test) is False
        assert block_has_reset_marker(b_reset) is False

    doc = textwrap.dedent("""\
        [source,python,shared=false]
        ----
        assert False
        ----

        [source,python,test=false]
        ----
        assert False
        ----
        """)
    assert extract_blocks(doc, mode="explicit") == []

    blocks = [
        MockBlock("x = 42", attributes={"shared": "true"}),
        MockBlock("assert 'x' not in globals()", attributes={"shared": "none"}),
    ]
    shared_globals: dict[str, object] = {}
    result = run_blocks(blocks, globs=shared_globals, fail_fast=True)
    assert result.passed == 2
    assert shared_globals == {}
