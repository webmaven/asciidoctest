import textwrap


def test_adoc_collection_explicit_mode(pytester):
    # Create an .adoc file with one marked test and one unmarked
    adoc_content = textwrap.dedent("""\
        = Sample Adoc
        
        This block is unmarked and should be skipped in explicit mode:
        [source,python]
        ----
        x = 100
        assert x == 200
        ----
        
        This block is marked and should be executed:
        [source,python,test]
        ----
        y = 42
        assert y == 42
        ----
        """)
    pytester.makefile(".adoc", sample=adoc_content)
    # Run pytest. By default it should run in explicit mode
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=1, failed=0, skipped=0)


def test_adoc_collection_eager_mode(pytester):
    # Create an .adoc file with one marked test and one unmarked
    adoc_content = textwrap.dedent("""\
        = Sample Adoc
        
        This block has no test marker:
        [source,python]
        ----
        x = 100
        assert x == 200
        ----
        """)
    pytester.makefile(".adoc", sample=adoc_content)
    # Run pytest in eager mode (via cli option)
    result = pytester.runpytest("-v", "--asciidoctest-mode=eager")
    # It should run the unmarked block, which has an assertion failure
    result.assert_outcomes(passed=0, failed=1, skipped=0)
    assert "AssertionError" in result.stdout.str()


def test_python_docstring_collection(pytester):
    # Create a Python file with an AsciiDoc docstring doctest
    py_content = textwrap.dedent("""\
        def add(a, b):
            \"\"\"
            Sum two numbers in AsciiDoc.
            
            [source,python,test]
            ----
            >>> add(3, 4)
            7
            ----
            \"\"\"
            return a + b
        """)
    pytester.makepyfile(module=py_content)
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=1, failed=0)


def test_python_docstring_collection_eager_mode(pytester):
    py_content = textwrap.dedent("""\
        def compute():
            \"\"\"
            [source,python]
            ----
            assert 1 + 1 == 3
            ----
            \"\"\"
            pass
        """)
    pytester.makepyfile(module=py_content)
    result = pytester.runpytest("-v", "--asciidoctest-mode=eager")
    result.assert_outcomes(passed=0, failed=1)
    assert "AssertionError" in result.stdout.str()


def test_python_docstring_collection_eager_mode_disabled_by_explicit(pytester):
    py_content = textwrap.dedent("""\
        def compute():
            \"\"\"
            [source,python]
            ----
            assert 1 + 1 == 3
            ----
            
            [source,python,test]
            ----
            assert 2 + 2 == 4
            ----
            \"\"\"
            pass
        """)
    pytester.makepyfile(module=py_content)
    result = pytester.runpytest("-v", "--asciidoctest-mode=eager")
    result.assert_outcomes(passed=1, failed=0)


def test_adoc_failure_reporting(pytester):
    adoc_content = textwrap.dedent("""\
        = Doc
        
        [source,python,test]
        ----
        >>> 1 + 1
        99
        ----
        """)
    pytester.makefile(".adoc", sample=adoc_content)
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=0, failed=1)
    stdout = result.stdout.str()
    assert "Test block failure at line 5" in stdout
    assert "Expected:" in stdout
    assert "99" in stdout
    assert "Got:" in stdout
    assert "2" in stdout


def test_python_docstring_collection_with_whitespace_spacing(pytester):
    # Verify pre-filter handles spaces in [source, python]
    py_content = textwrap.dedent("""\
        def greet(name):
            \"\"\"
            [source,  python , test]
            ----
            >>> greet("Alice")
            'Hello, Alice'
            ----
            \"\"\"
            return f"Hello, {name}"
        """)
    pytester.makepyfile(module_ws=py_content)
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=1, failed=0)


def test_items_collect_without_private_fixture_mutations(pytester):
    adoc_content = textwrap.dedent("""\
        = Sample Adoc
        [source,python,test]
        ----
        x = 1
        assert x == 1
        ----
        """)
    pytester.makefile(".adoc", sample=adoc_content)
    pytester.makepyfile(
        sample_mod="""\
        def fn():
            '''
            [source,python,test]
            ----
            >>> 1 + 1
            2
            ----
            '''
            pass
        """
    )
    items, _ = pytester.inline_genitems()
    assert len(items) == 2
    for item in items:
        assert "_fixtureinfo" not in item.__dict__
        assert item._fixtureinfo.argnames == ()


def test_pytest_runs_without_config_warnings(pytester):
    adoc_content = textwrap.dedent("""\
        = Clean Config Check
        [source,python,test]
        ----
        assert 1 == 1
        ----
        """)
    pytester.makefile(".adoc", sample=adoc_content)
    result = pytester.runpytest("-W", "error::pytest.PytestConfigWarning")
    result.assert_outcomes(passed=1, failed=0)


def test_adoc_collection_eager_mode_via_ini(pytester):
    pytester.makeini("""\
        [pytest]
        asciidoctest_mode = eager
        """)
    adoc_content = textwrap.dedent("""\
        = Sample Adoc

        [source,python]
        ----
        assert 1 == 2
        ----
        """)
    pytester.makefile(".adoc", sample=adoc_content)
    result = pytester.runpytest("-v")
    result.assert_outcomes(passed=0, failed=1, skipped=0)


def test_python_docstring_collection_eager_google_without_prompt(pytester):
    py_content = textwrap.dedent("""\
        def compute():
            \"\"\"
            Compute something.

            Examples:
                ```python
                assert 1 + 1 == 3
                ```
            \"\"\"
            pass
        """)
    pytester.makepyfile(google_only=py_content)
    result = pytester.runpytest("-v", "--asciidoctest-mode=eager")
    result.assert_outcomes(passed=0, failed=1)
    assert "AssertionError" in result.stdout.str()


def test_pytest_plugin_import_does_not_eagerly_import_asciidoctrine():
    """Importing asciidoctest.pytest_plugin must not import asciidoctrine or asciidocstring."""
    import subprocess
    import sys

    code = (
        "import sys; "
        "import asciidoctest.pytest_plugin; "
        "assert 'asciidoctrine' not in sys.modules, 'asciidoctrine imported eagerly'; "
        "assert 'asciidocstring' not in sys.modules, 'asciidocstring imported eagerly'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
