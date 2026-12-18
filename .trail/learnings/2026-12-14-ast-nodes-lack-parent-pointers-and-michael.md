---
title: AST nodes lack parent pointers and Title text is stored in inlines and value
author: Michael
date: 2026-12-14
branch: refactor/asciidoctrine-next
id: l-f6193707
scope: repo
status: active
src: agent
touches:
  - ".agents/rules/antigravity-rtk-rules.md"
  - ".pre-commit-config.yaml"
  - AGENTS.adoc
  - CHANGELOG.adoc
  - LICENSE
  - SECURITY.adoc
  - asciidoctest/__init__.py
  - asciidoctest/docstring_extractor.py
  - asciidoctest/parser.py
  - asciidoctest/py.typed
---

# AST nodes lack parent pointers and Title text is stored in inlines and value

## Decided
* When traversing the `asciidoctrine` AST, context (like the current Section title or ID) must be tracked top-down during the recursive walk (e.g., passing `current_section` as an argument). 
* To extract text from a `Title` node, iterate over `node.inlines` (not `.elements`) and read the `.value` (not `.text`) of the inline nodes (like `Text`).
* Mypy requires `ExecutableBlock._markers` and `_roles` to be initialized as `list[str]`, not `tuple`.

## Tried and ruled out
* We tried checking `hasattr(node, "parent")` to traverse upwards to find the enclosing Section for a test block. This fails because the AST nodes do not retain parent references.
* We tried reading `node.text` and `node.elements` for Title extraction. This raised `AttributeError`s.

## Watch out
* `asciidoctrine.preprocessor.PreprocessorError` is raised for missing includes during `parse_to_ast(..., preprocess_directives=True)`, not `ValueError`.
* Catching generic `Exception` during `pytest`'s module loading phase (`runtest`) can mask `ImportError`s from missing loader specs. Always let `ImportError` bubble up or handle it explicitly.
