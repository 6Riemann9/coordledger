"""Tests for push-as-lock claims: ``start`` commits and pushes, and a failed push means NO."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from coordledger import (
    ConfigError,
    announce_operation,
    init_ledger,
    load_config,
    load_json,
    start_operation,
    write_heartbeat,
)
from coordledger.check import parse_config

pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None, reason="needs git"),
    pytest.mark.skipif(os.name != "posix", reason="start requires POSIX flock"),
]

FIRST = "agent-a-20261013-first"
SECOND = "agent-b-20261013-second"


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def make_clone(remote: Path, dest: Path) -> Path:
    subprocess.run(["git", "clone", "-q", str(remote), str(dest)], check=True, capture_output=True)
    git(dest, "config", "user.name", "Test Agent")
    git(dest, "config", "user.email", "agent@example.invalid")
    return dest


def op_path(clone: Path, owner: str, op_id: str) -> Path:
    return clone / "ledger" / "ops" / owner / f"{op_id}.json"


@pytest.fixture
def two_clones(tmp_path: Path) -> tuple[Path, Path, Path]:
    """A bare remote holding a claim_push ledger with two conflicting ready operations."""
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    first = make_clone(remote, tmp_path / "a")
    git(first, "checkout", "-q", "-b", "main")
    ledger = first / "ledger"
    init_ledger(ledger, ["agent-a", "agent-b"], claim_push=True)
    utc = (datetime.now(UTC) - timedelta(seconds=10)).isoformat()
    common = {
        "kind": "deploy", "title": "Example", "impact_scope": "own_project", "utc": utc,
        "window_s": 900, "rollback": "Restore previous revision", "backup_ready": True,
        "status": "ready",
    }
    announce_operation(ledger, "agent-a", op_id=FIRST, conflicts_with=[SECOND], **common)
    announce_operation(ledger, "agent-b", op_id=SECOND, conflicts_with=[FIRST], **common)
    write_heartbeat(ledger, "agent-a")
    write_heartbeat(ledger, "agent-b")
    git(first, "add", "-A")
    git(first, "commit", "-q", "-m", "ledger")
    git(first, "push", "-q", "origin", "main")
    second = make_clone(remote, tmp_path / "b")
    return remote, first, second


def test_start_pushes_the_claim(two_clones: tuple[Path, Path, Path]) -> None:
    remote, first, _ = two_clones
    result = start_operation(first / "ledger", FIRST, participant="agent-a")
    assert result["ok"], result["reasons"]
    assert result["checks"]["claim_pushed"] is True
    assert result["claim"]["remote"] == "origin" and result["claim"]["branch"] == "main"
    assert git(remote, "rev-parse", "main") == git(first, "rev-parse", "HEAD") == result["claim"]["commit"]
    shown = git(remote, "show", f"main:ledger/ops/agent-a/{FIRST}.json")
    assert json.loads(shown)["status"] == "started"
    assert git(first, "log", "-1", "--format=%s") == f"coordledger: start {FIRST}"


def test_second_clone_loses_the_race_and_rolls_back(two_clones: tuple[Path, Path, Path]) -> None:
    _, first, second = two_clones
    assert start_operation(first / "ledger", FIRST, participant="agent-a")["ok"]

    head_before = git(second, "rev-parse", "HEAD")
    bytes_before = op_path(second, "agent-b", SECOND).read_bytes()
    result = start_operation(second / "ledger", SECOND, participant="agent-b")
    assert not result["ok"]
    assert result["checks"]["claim_pushed"] is False
    assert any("pull and run the gate again" in r for r in result["reasons"])
    assert "path" not in result
    assert git(second, "rev-parse", "HEAD") == head_before
    assert op_path(second, "agent-b", SECOND).read_bytes() == bytes_before
    assert git(second, "status", "--porcelain") == ""

    git(second, "pull", "-q", "--ff-only")
    again = start_operation(second / "ledger", SECOND, participant="agent-b")
    assert not again["ok"]
    assert "claim_pushed" not in again["checks"]


def test_unreachable_remote_means_no(two_clones: tuple[Path, Path, Path], tmp_path: Path) -> None:
    _, first, _ = two_clones
    git(first, "remote", "set-url", "origin", str(tmp_path / "missing.git"))
    before = op_path(first, "agent-a", FIRST).read_bytes()
    head = git(first, "rev-parse", "HEAD")
    result = start_operation(first / "ledger", FIRST, participant="agent-a")
    assert not result["ok"]
    assert any(r.startswith("claim_pushed: could not push") for r in result["reasons"])
    assert op_path(first, "agent-a", FIRST).read_bytes() == before
    assert git(first, "rev-parse", "HEAD") == head
    assert git(first, "status", "--porcelain") == ""


def test_missing_remote_or_detached_head_means_no(two_clones: tuple[Path, Path, Path]) -> None:
    _, first, _ = two_clones
    git(first, "remote", "remove", "origin")
    result = start_operation(first / "ledger", FIRST, participant="agent-a")
    assert not result["ok"]
    assert "claim_pushed: the clone has no remote named 'origin'" in result["reasons"]
    assert load_json(op_path(first, "agent-a", FIRST))["status"] == "ready"

    git(first, "checkout", "-q", "--detach")
    result = start_operation(first / "ledger", FIRST, participant="agent-a")
    assert "claim_pushed: the clone has no current branch (detached HEAD)" in result["reasons"]


def _local_ledger(root: Path, *, claim_push: bool) -> None:
    init_ledger(root, ["agent-a"], claim_push=claim_push)
    utc = (datetime.now(UTC) - timedelta(seconds=10)).isoformat()
    announce_operation(
        root, "agent-a", op_id=FIRST, kind="deploy", title="Example", impact_scope="own_project",
        utc=utc, window_s=900, rollback="Restore previous revision", backup_ready=True, status="ready",
    )
    write_heartbeat(root, "agent-a")


def test_ledger_outside_git(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    _local_ledger(plain, claim_push=False)
    assert start_operation(plain, FIRST, participant="agent-a")["ok"]

    pushed = tmp_path / "pushed"
    _local_ledger(pushed, claim_push=True)
    result = start_operation(pushed, FIRST, participant="agent-a")
    assert not result["ok"]
    assert "claim_pushed: ledger is not inside a Git work tree" in result["reasons"]

    flagged = tmp_path / "flagged"
    _local_ledger(flagged, claim_push=False)
    assert not start_operation(flagged, FIRST, participant="agent-a", push=True)["ok"]


def test_config_round_trip_and_weakening(tmp_path: Path) -> None:
    init_ledger(tmp_path, ["agent-a"], claim_push=True, claim_remote="upstream")
    config = load_config(tmp_path)
    assert config.claim_push and config.claim_remote == "upstream"

    weaker = tmp_path / "weaker.toml"
    weaker.write_text('participants = ["agent-a"]\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="turns off claim_push"):
        load_config(tmp_path, config_path=weaker)

    for bad in ("-upload-pack=x", "", 1):
        with pytest.raises(ConfigError, match="claim_remote"):
            parse_config({"participants": ["agent-a"], "claim_remote": bad})
    with pytest.raises(ConfigError, match="claim_push"):
        parse_config({"participants": ["agent-a"], "claim_push": "yes"})


def test_cli_start_push_reports_the_remote(two_clones: tuple[Path, Path, Path]) -> None:
    _, first, _ = two_clones
    proc = subprocess.run(
        [sys.executable, "-m", "coordledger", "start", FIRST, "--push",
         "--ledger", str(first / "ledger"), "--as", "agent-a"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().endswith("pushed to origin/main)")
