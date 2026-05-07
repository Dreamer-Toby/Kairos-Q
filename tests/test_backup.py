from __future__ import annotations

from src.recovery import BackupManager


class DummyNotifier:
    def send(self, level: str, title: str, message: str, channel: str | None = None):
        return {"level": level, "title": title, "message": message}


def test_backup_create_copies_files(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("hello", encoding="utf-8")
    manager = BackupManager(tmp_path / "backups", notification_manager=DummyNotifier())

    result = manager.create_backup(backup_id="b1", sources=[source])

    assert result.status == "ok"
    assert (tmp_path / "backups" / "b1" / "source.txt").read_text(encoding="utf-8") == "hello"


def test_backup_restore_overwrites_destination(tmp_path) -> None:
    source = tmp_path / "source.txt"
    target = tmp_path / "target.txt"
    source.write_text("backup", encoding="utf-8")
    target.write_text("old", encoding="utf-8")
    manager = BackupManager(tmp_path / "backups", notification_manager=DummyNotifier())
    manager.create_backup(backup_id="b1", sources=[source])

    manager.restore_backup("b1", restore_map={"source.txt": target})

    assert target.read_text(encoding="utf-8") == "backup"


def test_backup_cleanup_keeps_recent_backups(tmp_path) -> None:
    manager = BackupManager(tmp_path / "backups", notification_manager=DummyNotifier())
    for index in range(4):
        source = tmp_path / f"source_{index}.txt"
        source.write_text(str(index), encoding="utf-8")
        manager.create_backup(backup_id=f"b{index}", sources=[source])

    removed = manager.cleanup_old_backups(keep=2)

    assert removed == 2
    assert len([item for item in (tmp_path / "backups").iterdir() if item.is_dir()]) == 2


def test_backup_manifest_contains_file_size(tmp_path) -> None:
    source = tmp_path / "source.txt"
    source.write_text("hello", encoding="utf-8")
    manager = BackupManager(tmp_path / "backups", notification_manager=DummyNotifier())

    result = manager.create_backup(backup_id="b1", sources=[source])
    latest = manager.latest_backup()

    assert result.total_size_bytes == 5
    assert latest["total_size_bytes"] == 5
