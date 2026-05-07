from __future__ import annotations

import json

from src.recovery import VersionTracker


def test_version_tracker_hashes_files(tmp_path) -> None:
    file_path = tmp_path / "strategy.py"
    file_path.write_text("print('x')", encoding="utf-8")
    tracker = VersionTracker(tmp_path)

    digest = tracker.file_hash(file_path)

    assert len(digest) == 32


def test_version_tracker_collects_without_git(tmp_path) -> None:
    strategy = tmp_path / "s.py"
    config = tmp_path / "c.json"
    strategy.write_text("x = 1", encoding="utf-8")
    config.write_text("{}", encoding="utf-8")
    tracker = VersionTracker(tmp_path)

    info = tracker.collect(strategy_files=[strategy], config_files=[config])

    assert info.git_commit is None
    assert "s.py" in info.strategy_file_hashes
    assert "c.json" in info.config_file_hashes


def test_version_tracker_writes_version_info(tmp_path) -> None:
    strategy = tmp_path / "strategy.py"
    strategy.write_text("x = 1", encoding="utf-8")
    target = tmp_path / "run"

    path = VersionTracker(tmp_path).write_version_info(target, strategy_files=[strategy], config_files=[])

    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["strategy_file_hashes"]
    assert payload["timestamp"]


def test_version_tracker_gracefully_handles_missing_files(tmp_path) -> None:
    info = VersionTracker(tmp_path).collect(strategy_files=[tmp_path / "missing.py"], config_files=[])

    assert info.strategy_file_hashes == {}
