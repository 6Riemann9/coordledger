"""Commit-and-push claims: let a Git remote decide which of two clones starts first.

The local writer lock only stops two processes on one machine. When ``claim_push`` is on,
``coordledger start`` also commits the ``started`` record and pushes it. A push the remote
rejects (someone else pushed first), a remote that cannot be reached, or a push that does not
finish in time all count as NO, and the local commit and record are rolled back.

Unlike :mod:`coordledger.gitinfo`, these helpers write. They keep the user's own global Git
configuration, because a push needs the user's identity and credential helpers, but they still
turn off hooks, ``core.fsmonitor``, commit signing and the ``ext::`` transport, and never prompt.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

_SAFE_OPTIONS = (
    "-c", "core.fsmonitor=false",
    "-c", "protocol.ext.allow=never",
    "-c", f"core.hooksPath={os.devnull}",
    "-c", "commit.gpgsign=false",
)
_LOCAL_TIMEOUT_S = 30
PUSH_TIMEOUT_S = 60


class _Timeout(Exception):
    pass


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    env.pop("GIT_INDEX_FILE", None)
    return env


def _git(cwd: Path, *args: str, timeout: float = _LOCAL_TIMEOUT_S) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", *_SAFE_OPTIONS, "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            env=_env(),
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise _Timeout from exc
    except (OSError, subprocess.SubprocessError):
        return None


def _ok(proc: subprocess.CompletedProcess[str] | None) -> bool:
    return proc is not None and proc.returncode == 0


def _detail(proc: subprocess.CompletedProcess[str] | None) -> str:
    if proc is None:
        return "git could not be run"
    text = (proc.stderr or proc.stdout or "").strip().splitlines()
    return text[-1] if text else f"git exited with {proc.returncode}"


@dataclass(frozen=True)
class ClaimTarget:
    """Where a claim will be pushed: the clone's work tree, its branch, and the remote."""

    top: Path
    branch: str
    remote: str


def prepare(root: Path, remote: str) -> tuple[ClaimTarget | None, str | None]:
    """Check that ``root`` can push claims. Returns ``(target, None)`` or ``(None, reason)``."""
    try:
        inside = _git(root, "rev-parse", "--show-toplevel")
        if not _ok(inside):
            return None, "ledger is not inside a Git work tree"
        assert inside is not None
        top = Path(inside.stdout.strip())
        branch = _git(top, "symbolic-ref", "--quiet", "--short", "HEAD")
        if not _ok(branch):
            return None, "the clone has no current branch (detached HEAD)"
        assert branch is not None
        if not _ok(_git(top, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")):
            return None, "the clone has no commits yet"
        if not _ok(_git(top, "remote", "get-url", "--", remote)):
            return None, f"the clone has no remote named {remote!r}"
    except _Timeout:
        return None, "git did not answer in time"
    return ClaimTarget(top=top, branch=branch.stdout.strip(), remote=remote), None


def commit_and_push(target: ClaimTarget, path: Path, message: str) -> tuple[str | None, str | None, bool]:
    """Commit only ``path`` and push it.

    Returns ``(commit, None, False)`` on success. On failure returns ``(None, reason, made)``,
    where ``made`` says a local commit exists and must be undone with :func:`undo_commit`.
    """
    rel = os.path.relpath(path.resolve(), target.top.resolve())
    try:
        if not _ok(added := _git(target.top, "add", "--", rel)):
            return None, f"could not stage the claim: {_detail(added)}", False
        committed = _git(target.top, "commit", "--quiet", "--no-verify", "--only", "-m", message, "--", rel)
        if not _ok(committed):
            _git(target.top, "reset", "--quiet", "HEAD", "--", rel)
            return None, f"could not commit the claim: {_detail(committed)}", False
        head = _git(target.top, "rev-parse", "HEAD")
        sha = head.stdout.strip() if _ok(head) and head is not None else None
    except _Timeout:
        return None, "git did not answer in time while committing the claim", False
    try:
        pushed = _git(
            target.top,
            "push", "--porcelain", "--no-verify", target.remote,
            f"HEAD:refs/heads/{target.branch}",
            timeout=PUSH_TIMEOUT_S,
        )
    except _Timeout:
        return None, (
            f"push to {target.remote} did not finish within {PUSH_TIMEOUT_S}s; it may or may not "
            "have landed, so pull and look before trying again"
        ), True
    if _ok(pushed):
        return sha, None, False
    out = (pushed.stdout if pushed is not None else "") + (pushed.stderr if pushed is not None else "")
    if "[rejected]" in out or "non-fast-forward" in out or "fetch first" in out:
        return None, (
            f"{target.remote} already has newer commits on {target.branch} (another clone may have "
            "claimed first); pull and run the gate again"
        ), True
    return None, f"could not push the claim to {target.remote}: {_detail(pushed)}", True


def undo_commit(target: ClaimTarget, path: Path) -> None:
    """Drop the claim commit made by :func:`commit_and_push` and unstage ``path``."""
    rel = os.path.relpath(path.resolve(), target.top.resolve())
    try:
        _git(target.top, "reset", "--quiet", "--soft", "HEAD~1")
        _git(target.top, "reset", "--quiet", "HEAD", "--", rel)
    except _Timeout:
        pass
