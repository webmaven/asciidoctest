"""CLI integration tests using local, trusted examples."""

import subprocess
import sys
from pathlib import Path

import pytest

from asciidoctest.cli import main


def test_module(tmp_path: Path) -> None:
    doc = tmp_path / "example.adoc"
    doc.write_text(
        "[source,python,test]\n----\nassert 1 + 1 == 2\n----\n", encoding="utf-8"
    )
    result = subprocess.run(
        [sys.executable, "-m", "asciidoctest", str(doc)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "1 passed, 0 failed" in result.stdout


def test_directory_and_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    doc = tmp_path / "example.adoc"
    doc.write_text(
        "[source,python]\n----\nassert False, 'unmarked'\n----\n", encoding="utf-8"
    )
    assert main([str(tmp_path)]) == 0
    assert "0 passed, 0 failed" in capsys.readouterr().out
    assert main([str(tmp_path), "--mode=eager"]) == 1
    assert "unmarked" in capsys.readouterr().err


@pytest.mark.parametrize("flags", [[], ["--fail-fast"], ["--no-fail-fast"]])
def test_failure_handling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: list[str]
) -> None:
    first = tmp_path / "first.adoc"
    first.write_text(
        "[source,python,test]\n----\nassert False, 'first failure'\n----\n",
        encoding="utf-8",
    )
    second = tmp_path / "second.py"
    second.write_text(
        '"""\n[source,python,test]\n----\nassert False, \'second failure\'\n----\n"""\n',
        encoding="utf-8",
    )
    assert main([*flags, str(first), str(second)]) == 1
    output = capsys.readouterr()
    assert "first failure" in output.err
    if "--no-fail-fast" in flags:
        assert "second failure" in output.err
        assert "0 passed, 2 failed" in output.out
    else:
        assert "second failure" not in output.err


@pytest.mark.parametrize("flags", [[], ["--fail-fast"], ["--no-fail-fast"]])
def test_directory_failure_names_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: list[str]
) -> None:
    (tmp_path / "example.adoc").write_text(
        "[source,python,test]\n----\nassert True\n----\n", encoding="utf-8"
    )
    guide = tmp_path / "guide"
    guide.mkdir()
    broken = guide / "example.adoc"
    broken.write_text(
        "[source,python,test]\n----\nassert False, 'broken example'\n----\n",
        encoding="utf-8",
    )
    assert main([*flags, str(tmp_path)]) == 1
    error = capsys.readouterr().err
    assert error.startswith(f"{broken}: ")
    assert "broken example" in error


def test_shared_state_is_per_file(tmp_path: Path) -> None:
    first = tmp_path / "first.adoc"
    first.write_text(
        "[source,python,shared]\n----\nx = 42\n----\n\n"
        "[source,python,shared]\n----\nassert x == 42\n----\n\n"
        "[source,python,test]\n----\nassert 'x' not in globals()\n----\n",
        encoding="utf-8",
    )
    second = tmp_path / "second.adoc"
    second.write_text(
        "[source,python,shared]\n----\nassert 'x' not in globals()\n----\n",
        encoding="utf-8",
    )
    assert main([str(tmp_path)]) == 0


def test_named_context_and_reset(tmp_path: Path) -> None:
    doc = tmp_path / "contexts.adoc"
    doc.write_text(
        '[source,python,shared="sample"]\n----\nvalue = 7\n----\n\n'
        "[source,python,shared]\n----\nassert 'value' not in globals()\n----\n\n"
        '[source,python,shared="sample"]\n----\nassert value == 7\n----\n\n'
        "[source,python,reset]\n----\npass\n----\n\n"
        '[source,python,shared="sample"]\n----\n'
        "assert 'value' not in globals()\n----\n",
        encoding="utf-8",
    )
    assert main([str(doc), "--no-fail-fast"]) == 0


@pytest.mark.parametrize("name", ["missing.adoc", "not-a-test.txt"])
def test_invalid_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], name: str
) -> None:
    (tmp_path / "not-a-test.txt").touch()
    with pytest.raises(SystemExit) as error:
        main([str(tmp_path / name)])
    assert error.value.code == 2
    assert name in capsys.readouterr().err
