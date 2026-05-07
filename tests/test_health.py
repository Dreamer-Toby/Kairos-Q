from __future__ import annotations

from src.scheduler.health import HealthChecker, HealthItem, HealthReport, _overall_status


def test_health_item_to_dict() -> None:
    item = HealthItem("duckdb", "healthy", "ok")

    assert item.to_dict() == {"name": "duckdb", "status": "healthy", "message": "ok"}


def test_health_report_to_dict() -> None:
    report = HealthReport(overall_status="healthy", items=[HealthItem("logs", "healthy", "ok")])

    payload = report.to_dict()

    assert payload["overall_status"] == "healthy"
    assert payload["items"] == [{"name": "logs", "status": "healthy", "message": "ok"}]


def test_overall_status_degraded_when_any_item_degraded() -> None:
    items = [HealthItem("a", "healthy", "ok"), HealthItem("b", "degraded", "late")]

    assert _overall_status(items) == "degraded"


def test_overall_status_unhealthy_has_priority() -> None:
    items = [HealthItem("a", "degraded", "late"), HealthItem("b", "unhealthy", "broken")]

    assert _overall_status(items) == "unhealthy"


def test_health_checker_run_uses_item_statuses(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(HealthChecker, "check_duckdb", lambda self: HealthItem("duckdb", "healthy", "ok"))
    monkeypatch.setattr(HealthChecker, "check_sqlite", lambda self: HealthItem("sqlite", "healthy", "ok"))
    monkeypatch.setattr(HealthChecker, "check_data_freshness", lambda self: HealthItem("data", "degraded", "stale"))
    monkeypatch.setattr(HealthChecker, "check_disk_space", lambda self, path, name: HealthItem(name, "healthy", "ok"))

    report = HealthChecker(data_dir=tmp_path / "data", logs_dir=tmp_path / "logs").run()

    assert report.overall_status == "degraded"
    assert [item.name for item in report.items] == ["duckdb", "sqlite", "data", "data_disk", "logs_disk"]


def test_disk_space_check_can_report_unhealthy(tmp_path) -> None:
    checker = HealthChecker(data_dir=tmp_path / "data", logs_dir=tmp_path / "logs", min_free_mb=10**12)

    item = checker.check_disk_space(tmp_path, "tiny_disk")

    assert item.name == "tiny_disk"
    assert item.status == "unhealthy"
