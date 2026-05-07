from __future__ import annotations

import json

import pytest

import src.scheduler.tasks as task_module
from src.scheduler import TASK_REGISTRY, TaskScheduler, run_task


def test_scheduler_load_config_missing_returns_empty_jobs(tmp_path) -> None:
    scheduler = TaskScheduler(config_path=tmp_path / "missing.json", task_registry={})

    assert scheduler.load_config() == {"jobs": []}


def test_scheduler_load_config_reads_json(tmp_path) -> None:
    config_path = tmp_path / "scheduler.json"
    config_path.write_text(json.dumps({"jobs": [{"id": "j1", "task": "hello"}]}), encoding="utf-8")
    scheduler = TaskScheduler(config_path=config_path, task_registry={"hello": lambda: "ok"})

    assert scheduler.load_config()["jobs"][0]["id"] == "j1"


def test_scheduler_registers_enabled_jobs_from_config(tmp_path) -> None:
    scheduler = TaskScheduler(config_path=tmp_path / "scheduler.json", task_registry={"hello": lambda: "ok"})
    config = {
        "jobs": [
            {"id": "enabled", "task": "hello", "trigger": "interval", "schedule": {"minutes": 5}},
            {"id": "disabled", "task": "hello", "enabled": False},
        ]
    }

    jobs = scheduler.register_from_config(config)

    assert len(jobs) == 1
    assert jobs[0].job_id == "enabled"
    assert jobs[0].task == "hello"


def test_scheduler_execute_now_records_success(tmp_path) -> None:
    scheduler = TaskScheduler(config_path=tmp_path / "scheduler.json", task_registry={"hello": lambda name: {"name": name}})

    result = scheduler.execute_now("hello", name="秉辰")

    assert result["status"] == "ok"
    assert result["result"] == {"name": "秉辰"}
    assert scheduler.last_results["manual_hello"]["status"] == "ok"


def test_scheduler_unknown_task_raises(tmp_path) -> None:
    scheduler = TaskScheduler(config_path=tmp_path / "scheduler.json", task_registry={})

    with pytest.raises(KeyError):
        scheduler.add_job({"id": "bad", "task": "missing"})


def test_run_task_records_failure_without_raising(monkeypatch) -> None:
    sent: list[tuple[str, str, str]] = []

    class DummyNotificationManager:
        def send(self, level: str, title: str, message: str) -> None:
            sent.append((level, title, message))

    monkeypatch.setattr(task_module, "NotificationManager", DummyNotificationManager)

    def fail() -> None:
        raise RuntimeError("boom")

    result = run_task("failing_task", fail)

    assert result["status"] == "error"
    assert "boom" in result["error"]
    assert sent and sent[0][0] == "CRITICAL"


def test_scheduler_registry_contains_paper_trading_tasks() -> None:
    assert "paper_trading_daily_run" in TASK_REGISTRY
    assert "paper_trading_decay_check" in TASK_REGISTRY


def test_scheduler_registry_contains_recovery_tasks() -> None:
    assert "daily_backup" in TASK_REGISTRY
    assert "checkpoint_cleanup" in TASK_REGISTRY
    assert "backup_cleanup" in TASK_REGISTRY


def test_scheduler_registry_contains_intraday_cleanup_task() -> None:
    assert "intraday_bar_cleanup" in TASK_REGISTRY
