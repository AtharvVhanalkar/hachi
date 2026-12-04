"""Tests for scripts/check_docstrings.py (Issue #230)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import check_docstrings  # noqa: E402


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _init_repo(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-b", "main")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test User")
    (tmp_path / "src" / "pkg").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "pkg" / "mod.py").write_text(
        '"""Module summary."""\n\n\ndef ok() -> None:\n    """Return nothing."""\n',
        encoding="utf-8",
    )
    (tmp_path / "tests" / "test_mod.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "initial")
    return tmp_path


def test_collect_changed_src_files_ignores_non_src_and_deleted(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _git(repo, "checkout", "-b", "feat/test")

    # Modify a test file (outside src/) and add a new src/ file.
    (repo / "tests" / "test_mod.py").write_text("def test_ok(): assert True\n", encoding="utf-8")
    (repo / "src" / "pkg" / "added.py").write_text('"""Added module."""\n', encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "add file")

    changed = check_docstrings.collect_changed_src_files(base="main", cwd=repo)
    assert changed == ["src/pkg/added.py"]

    # Deleting a file under src/ must not be returned.
    (repo / "src" / "pkg" / "added.py").unlink()
    _git(repo, "add", "-u")
    _git(repo, "commit", "-m", "delete file")

    assert check_docstrings.collect_changed_src_files(base="main", cwd=repo) == []


def test_collect_changed_src_files_includes_working_tree(
    tmp_path: Path, monkeypatch: object
) -> None:
    repo = _init_repo(tmp_path)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)  # type: ignore[attr-defined]

    (repo / "src" / "pkg" / "mod.py").write_text('"""Updated."""\n', encoding="utf-8")
    (repo / "src" / "pkg" / "untracked.py").write_text('"""New."""\n', encoding="utf-8")

    changed = check_docstrings.collect_changed_src_files(base=None, cwd=repo)
    assert changed == ["src/pkg/mod.py", "src/pkg/untracked.py"]


def test_main_skips_when_no_src_files_changed(monkeypatch: object) -> None:
    monkeypatch.setattr(  # type: ignore[attr-defined]
        check_docstrings, "collect_changed_src_files", lambda base=None, cwd=ROOT: []
    )
    assert check_docstrings.main([]) == 0


def test_main_enforces_google_docstring_layout(tmp_path: Path, monkeypatch: object) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[tool.ruff.lint.pydocstyle]\nconvention = "google"\n',
        encoding="utf-8",
    )
    bad_file = tmp_path / "src" / "bad.py"
    bad_file.parent.mkdir(parents=True)
    # Missing trailing period (D400) and blank line after summary (D205)
    bad_file.write_text('"""bad summary\nmore text\n"""\n', encoding="utf-8")

    good_file = tmp_path / "src" / "good.py"
    good_file.write_text(
        '"""Good summary."""\n\n\n'
        "def fn(x: int) -> int:\n"
        '    """Double x.\n\n'
        "    Args:\n"
        "        x: Input.\n\n"
        "    Returns:\n"
        "        Doubled value.\n"
        '    """\n'
        "    return x * 2\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(check_docstrings, "ROOT", tmp_path)  # type: ignore[attr-defined]
    assert check_docstrings.main(["src/bad.py"]) != 0
    assert check_docstrings.main(["src/good.py"]) == 0
