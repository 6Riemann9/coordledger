"""Tests for error handling and ignore rules in coordledger.gate.load_acks."""

from __future__ import annotations

import json
from pathlib import Path

from coordledger.check import load_config
from coordledger.gate import load_acks
from coordledger.ops import announce_operation, init_ledger, write_ack


def _setup_ledger(tmp_path: Path) -> tuple[Path, str]:
    init_ledger(
        tmp_path,
        participants=["agent-a", "agent-b"],
        prerequisites={"hard_reset": {"backup_verified": "pass"}},
    )
    op_id = "agent-a-20261013-hard-reset"
    announce_operation(
        tmp_path,
        "agent-a",
        op_id=op_id,
        kind="hard_reset",
        title="Planned host reboot",
        services=["whole-host"],
        impact_scope="shared",
        utc="2026-10-13T07:30:00Z",
        window_s=900,
        rollback="Boot previous kernel entry",
        backup_ready=True,
        backup_detail="Verified snapshot",
        prerequisites={"backup_verified": "pass"},
        status="ready",
    )
    write_ack(tmp_path, "agent-b", op_id, at="2026-10-12T12:00:00Z")
    return tmp_path, op_id


def test_ack_path_is_file_not_directory(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    ack_dir = ledger / "ack"
    for child in ack_dir.iterdir():
        child.unlink()
    ack_dir.rmdir()
    ack_dir.write_text("not a dir", encoding="utf-8")

    acks, errors = load_acks(ledger, op_id, config)
    assert acks == []
    assert any("not a directory" in e for e in errors)


def test_subdirectory_inside_ack_dir_is_recorded(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    (ledger / "ack" / "nested").mkdir()

    acks, errors = load_acks(ledger, op_id, config)
    assert len(acks) == 1
    assert any("unexpected subdirectory inside ack/" in e for e in errors)


def test_ack_file_with_non_object_json_is_recorded(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    (ledger / "ack" / f"{op_id}.agent-a.json").write_text("[1, 2, 3]", encoding="utf-8")

    acks, errors = load_acks(ledger, op_id, config)
    assert len(acks) == 1
    assert any("not a JSON object" in e for e in errors)


def test_ack_filename_without_two_stem_parts_is_recorded(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    orig = ledger / "ack" / f"{op_id}.agent-b.json"
    orig.rename(ledger / "ack" / f"{op_id}.agent-b.extra.json")

    acks, errors = load_acks(ledger, op_id, config)
    assert acks == []
    assert any("filename must be <operation-id>.<acker>.json" in e for e in errors)


def test_ack_operation_id_mismatch_is_recorded(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    ack_path = ledger / "ack" / f"{op_id}.agent-b.json"
    obj = json.loads(ack_path.read_text(encoding="utf-8"))
    obj["operation_id"] = "agent-a-20261013-other-op"
    ack_path.write_text(json.dumps(obj), encoding="utf-8")

    acks, errors = load_acks(ledger, op_id, config)
    assert acks == []
    assert any("filename operation_id" in e for e in errors)


def test_ack_acker_mismatch_is_recorded(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    ack_path = ledger / "ack" / f"{op_id}.agent-b.json"
    obj = json.loads(ack_path.read_text(encoding="utf-8"))
    obj["acker"] = "agent-a"
    ack_path.write_text(json.dumps(obj), encoding="utf-8")

    acks, errors = load_acks(ledger, op_id, config)
    assert acks == []
    assert any("filename acker" in e for e in errors)


def test_non_json_files_and_other_op_broken_files_are_ignored(tmp_path: Path) -> None:
    ledger, op_id = _setup_ledger(tmp_path)
    config = load_config(ledger)
    (ledger / "ack" / "README.txt").write_text("notes", encoding="utf-8")
    (ledger / "ack" / "agent-a-20261014-unrelated.agent-b.json").write_text(
        "{not valid json", encoding="utf-8"
    )
    (ledger / "ack" / "agent-a-20261015-unrelated.agent-b.json").write_text(
        "[1, 2]", encoding="utf-8"
    )

    acks, errors = load_acks(ledger, op_id, config)
    assert len(acks) == 1
    assert errors == []
