from __future__ import annotations

import json

from src.notifications import (
    ConsoleChannel,
    FileChannel,
    Notification,
    NotificationManager,
    load_notification_config,
    notification_manager_from_config,
    read_notification_log,
)


def test_console_channel_outputs_message(capsys) -> None:
    channel = ConsoleChannel()

    channel.send(Notification(level="INFO", title="hello", message="world"))

    captured = capsys.readouterr()
    assert "[INFO] hello: world" in captured.out


def test_file_channel_writes_json_line(tmp_path) -> None:
    path = tmp_path / "notifications.log"
    channel = FileChannel(path=path)

    channel.send(Notification(level="WARNING", title="warn", message="check"))

    record = json.loads(path.read_text(encoding="utf-8").strip())
    assert record["level"] == "WARNING"
    assert record["title"] == "warn"


def test_notification_level_filter_skips_lower_level(tmp_path) -> None:
    path = tmp_path / "notifications.log"
    channel = FileChannel(path=path, min_level="WARNING")

    channel.send(Notification(level="INFO", title="skip", message="low"))
    channel.send(Notification(level="CRITICAL", title="keep", message="high"))

    records = read_notification_log(path)
    assert [item["title"] for item in records] == ["keep"]


def test_load_notification_config_missing_file_returns_empty(tmp_path) -> None:
    assert load_notification_config(tmp_path / "missing.json") == {}


def test_notification_manager_from_config_uses_configured_file_channel(tmp_path) -> None:
    log_path = tmp_path / "configured.log"
    config_path = tmp_path / "notifications.json"
    config_path.write_text(
        json.dumps({"channels": [{"type": "file", "path": str(log_path), "enabled": True}]}),
        encoding="utf-8",
    )

    manager = notification_manager_from_config(config_path)
    manager.send("INFO", "configured", "ok")

    assert read_notification_log(log_path)[0]["title"] == "configured"


def test_notification_manager_can_target_single_channel(tmp_path, capsys) -> None:
    path = tmp_path / "notifications.log"
    manager = NotificationManager(channels=[ConsoleChannel(), FileChannel(path=path)])

    manager.send("INFO", "file only", "message", channel="file")

    assert capsys.readouterr().out == ""
    assert read_notification_log(path)[0]["title"] == "file only"
