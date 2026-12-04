#!/usr/bin/env python
"""Docstring layout gate -- enforce Google convention on changed ``src/`` files.

Ruff's ``D`` (pydocstyle) rules are configured with ``convention = "google"`` in
``pyproject.toml``, but are omitted from global ``select`` because ``src/``
carries ~350 pre-existing layout violations. This script checks only the
``src/**/*.py`` files touched by a change so the codebase converts one file at a
time without one large pull request (Issue #230).

Stdlib only -- never imports the product.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE_REFS = ("upstream/main", "origin/main", "main")


def _run_git(args: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    """Run a git command in ``cwd`` and return the completed process."""
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def _resolve_base_ref(explicit_base: str | None, cwd: Path = ROOT) -> str | None:
    """Resolve the base git ref to diff against, or ``None`` if unavailable."""
    if explicit_base:
        return explicit_base
    gh_base = os.environ.get("GITHUB_BASE_REF", "").strip()
    if gh_base:
        return f"origin/{gh_base}"
    for candidate in DEFAULT_BASE_REFS:
        if _run_git(["rev-parse", "--verify", "--quiet", candidate], cwd=cwd).returncode == 0:
            return candidate
    return None


def _is_src_python_file(rel_path: str, cwd: Path = ROOT) -> bool:
    """Return True if ``rel_path`` is an existing Python file under ``src/``."""
    normalized = rel_path.replace("\\", "/").strip()
    if not normalized.startswith("src/") or not normalized.endswith(".py"):
        return False
    return (cwd / normalized).is_file()


def collect_changed_src_files(
    base: str | None = None,
    cwd: Path = ROOT,
) -> list[str]:
    """Collect sorted, deduplicated ``src/**/*.py`` paths touched by the current change.

    When ``base`` (or ``GITHUB_BASE_REF``) is set, compares ``<base>...HEAD``;
    otherwise combines branch commits since the base merge-base with staged,
    unstaged, and untracked files in the working tree.
    """
    candidates: set[str] = set()
    resolved_base = _resolve_base_ref(base, cwd=cwd)

    if resolved_base:
        diff_proc = _run_git(
            ["diff", "--name-only", "--diff-filter=ACMR", f"{resolved_base}...HEAD"],
            cwd=cwd,
        )
        if diff_proc.returncode != 0:
            diff_proc = _run_git(
                ["diff", "--name-only", "--diff-filter=ACMR", f"{resolved_base}..HEAD"],
                cwd=cwd,
            )
        if diff_proc.returncode == 0:
            candidates.update(diff_proc.stdout.splitlines())

    # Include working-tree changes only when running locally (no explicit/CI base).
    if not base and not os.environ.get("GITHUB_BASE_REF", "").strip():
        for git_args in (
            ["diff", "--name-only", "--diff-filter=ACMR"],
            ["diff", "--cached", "--name-only", "--diff-filter=ACMR"],
            ["ls-files", "--others", "--exclude-standard"],
        ):
            proc = _run_git(git_args, cwd=cwd)
            if proc.returncode == 0:
                candidates.update(proc.stdout.splitlines())

    return sorted(
        path.replace("\\", "/").strip()
        for path in candidates
        if _is_src_python_file(path, cwd=cwd)
    )


def _ruff_cmd() -> list[str]:
    """Return the argv prefix to invoke ruff."""
    ruff_exe = shutil.which("ruff")
    if ruff_exe:
        return [ruff_exe]
    return [sys.executable, "-m", "ruff"]


def main(argv: list[str] | None = None) -> int:
    """Run ``ruff check --select D`` on changed ``src/**/*.py`` files."""
    parser = argparse.ArgumentParser(
        description="Enforce Google docstring layout (ruff D rules) on changed src/ files."
    )
    parser.add_argument(
        "--base",
        default=None,
        help="Base git ref to diff against (defaults to GITHUB_BASE_REF or local main).",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Optional explicit file paths to check instead of detecting via git.",
    )
    args = parser.parse_args(argv)

    if args.files:
        targets = sorted(
            f.replace("\\", "/") for f in args.files if _is_src_python_file(f, cwd=ROOT)
        )
    else:
        targets = collect_changed_src_files(base=args.base, cwd=ROOT)

    if not targets:
        print("docstring-lint: no changed src/**/*.py files -- skipping.")
        return 0

    proc = subprocess.run(
        [*_ruff_cmd(), "check", "--select", "D", *targets],
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode == 0:
        print(f"docstring-lint: OK -- {len(targets)} changed file(s) pass Google docstring layout.")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
