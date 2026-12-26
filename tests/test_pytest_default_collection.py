"""Tests for default pytest collection of AsciiDoc and docstring doctests."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from asciidoctest.pytest_plugin import PythonDocstringFile, pytest_collect_file


@pytest.mark.parametrize(
    "snippet",
    [
        '"""Example.\n\n[source]\n----\nassert 1 == 1\n----\n"""\n',
        '"""Example.\n\n[listing]\n----\n>>> 1 + 1\n2\n----\n"""\n',
        '"""Example.\n\n>>> 2 + 2\n4\n"""\n',
    ],
)
def test_pytest_collect_file_discovers_default_source_listing_and_doctest(
    tmp_path: Path, snippet: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    py_file = tmp_path / "sample.py"
    py_file.write_text(snippet, encoding="utf-8")
    sentinel = object()
    monkeypatch.setattr(
        PythonDocstringFile, "from_parent", classmethod(lambda cls, *a, **kw: sentinel)
    )
    parent: Any = MagicMock()
    assert pytest_collect_file(py_file, parent) is sentinel
