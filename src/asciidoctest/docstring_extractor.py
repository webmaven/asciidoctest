"""Backward-compatible re-exports of high-level test runners from :mod:`asciidoctest.runner`."""

from asciidoctest.runner import (
    run_adoc as run_adoc,
)
from asciidoctest.runner import (
    run_adoc_file as run_adoc_file,
)
from asciidoctest.runner import (
    run_docstrings as run_docstrings,
)

__all__ = [
    "run_adoc",
    "run_adoc_file",
    "run_docstrings",
]
