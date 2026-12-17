"""Git pre-commit hook installer for WhyGuard."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from wg.schema import ValidationError

HOOK_MARKER = "# WHYGUARD_PRE_COMMIT_V2"

HOOK_SCRIPT = f"""#!/usr/bin/env bash
{HOOK_MARKER}
set -u

if [ "${{WHYGUARD_SKIP:-0}}" = "1" ]; then
  exit 0
fi

REPO_TOP=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
CLI_PATH="${{WHYGUARD_CLI:-$REPO_TOP/whyguard.py}}"

TMP_DIFF=$(mktemp)
cleanup() {{
  rm -f "$TMP_DIFF"
}}
trap cleanup EXIT

git diff --cached --unified=0 > "$TMP_DIFF"
if [ ! -s "$TMP_DIFF" ]; then
  exit 0
fi

python3 "$CLI_PATH" check-diff --diff-file "$TMP_DIFF"
STATUS=$?
if [ "$STATUS" -ne 0 ]; then
  echo "WhyGuard pre-commit hook blocked commit (exit $STATUS). Bypass once with: WHYGUARD_SKIP=1 git commit ..." >&2
  exit "$STATUS"
fi
exit 0
"""


def resolve_git_hooks_dir(repo_root: Path | None = None) -> Path:
    """Locate the active `.git/hooks` directory (supports standard repos and worktrees)."""
    cwd = repo_root or Path.cwd()
    proc = subprocess.run(
        ["git", "rev-parse", "--git-dir"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise ValidationError(f"not a git repository: {cwd}")
    git_dir = Path(proc.stdout.strip())
    if not git_dir.is_absolute():
        git_dir = (cwd / git_dir).resolve()
    return git_dir / "hooks"


def install_pre_commit_hook(repo_root: Path | None = None) -> tuple[Path, bool]:
    """Idempotently install WhyGuard's pre-commit hook.

    Returns `(hook_path, modified)` where `modified` is False if the hook was
    already installed.
    """
    hooks_dir = resolve_git_hooks_dir(repo_root=repo_root)
    hooks_dir.mkdir(parents=True, exist_ok=True)
    hook_path = hooks_dir / "pre-commit"

    if hook_path.exists():
        existing = hook_path.read_text(encoding="utf-8")
        if HOOK_MARKER in existing:
            return hook_path, False

    hook_path.write_text(HOOK_SCRIPT, encoding="utf-8")
    mode = hook_path.stat().st_mode
    hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return hook_path, True
