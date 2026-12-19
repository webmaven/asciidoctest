import textwrap

import pytest

from asciidoctest.parser import extract_blocks
from asciidoctest.runner import run_blocks


def test_parse_adoc_with_missing_illustrative_include():
    content = textwrap.dedent("""\
        = Document with Illustrative Include

        include::non_existent_file_illustrative.adoc[]

        [source,python,test]
        ----
        x = 10
        assert x == 10
        ----
        """)
    # Should not raise PreprocessorError
    blocks = extract_blocks(content, mode="explicit")
    assert len(blocks) == 1
    assert "assert x == 10" in blocks[0].code

    # Execute blocks
    shared_globals = {}
    run_blocks(blocks, globs=shared_globals, fail_fast=True)


def test_parse_adoc_with_custom_preprocess_directives_flag():
    content = textwrap.dedent("""\
        = Document

        [source,python,test]
        ----
        y = 20
        assert y == 20
        ----
        """)
    blocks = extract_blocks(content, mode="explicit", preprocess_directives=False)
    assert len(blocks) == 1


def test_parse_adoc_with_preprocess_directives_raises_on_missing_include():
    content = textwrap.dedent("""\
        = Document with Missing Include

        include::non_existent_file_mandatory.adoc[]

        [source,python,test]
        ----
        x = 10
        assert x == 10
        ----
        """)
    with pytest.raises(Exception, match="Include file not found"):
        extract_blocks(content, mode="explicit", preprocess_directives=True)
