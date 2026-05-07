from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import shutil
from typing import Any

from src.config import DATA_DIR, LOGS_DIR, MARKET_DB_PATH, RUNS_DB_PATH
from src.data.db import MarketDB
from src.logging import get_logger


@dataclass(frozen=True)
class HealthItem:
    name: str
    status: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "status": self.status, "message": self.message}


@dataclass(frozen=True)
class HealthReport:
    overall_status: str
    items: list[HealthItem] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"overall_status": self.overall_status, "items": [item.to_dict() for item in self.items]}


class HealthChecker:
    def __init__(self, *, data_dir: Path | str = DATA_DIR, logs_dir: Path | str = LOGS_DIR, min_free_mb: float = 100.0) -> None:
        self.data_dir = Path(data_dir)
        self.logs_dir = Path(logs_dir)
        self.min_free_mb = float(min_free_mb)
        self.logger = get_logger(__name__)

    def run(self) -> HealthReport:
        items = [
            self.check_duckdb(),
            self.check_sqlite(),
            self.check_data_freshness(),
            self.check_disk_space(self.data_dir, "data_disk"),
            self.check_disk_space(self.logs_dir, "logs_disk"),
        ]
        overall = _overall_status(items)
        self.logger.info("health_check status=%s", overall)
        return HealthReport(overall_status=overall, items=items)

    def check_duckdb(self) -> HealthItem:
        try:
            MarketDB(MARKET_DB_PATH).ensure_schema()
            return HealthItem("duckdb", "healthy", str(MARKET_DB_PATH))
        except Exception as exc:  # noqa: BLE001
            return HealthItem("duckdb", "unhealthy", str(exc))

    def check_sqlite(self) -> HealthItem:
        try:
            from src.analysis.db import RunsDB

            RunsDB(RUNS_DB_PATH).ensure_schema()
            return HealthItem("sqlite", "healthy", str(RUNS_DB_PATH))
        except Exception as exc:  # noqa: BLE001
            return HealthItem("sqlite", "unhealthy", str(exc))

    def check_data_freshness(self, max_age_hours: int = 48) -> HealthItem:
        try:
            versions = MarketDB(MARKET_DB_PATH).list_versions()
            if versions.empty:
                return HealthItem("data_freshness", "degraded", "no_market_versions")
            latest = versions["updated_at"].max()
            age_hours = (pd_timestamp_now() - latest).total_seconds() / 3600.0
            status = "healthy" if age_hours <= max_age_hours else "degraded"
            return HealthItem("data_freshness", status, f"latest_age_hours={age_hours:.1f}")
        except Exception as exc:  # noqa: BLE001
            return HealthItem("data_freshness", "degraded", str(exc))

    def check_disk_space(self, path: Path, name: str) -> HealthItem:
        path.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(path)
        free_mb = usage.free / 1024 / 1024
        status = "healthy" if free_mb >= self.min_free_mb else "unhealthy"
        return HealthItem(name, status, f"free_mb={free_mb:.1f}")


def pd_timestamp_now() -> Any:
    import pandas as pd

    return pd.Timestamp.now()


def _overall_status(items: list[HealthItem]) -> str:
    statuses = {item.status for item in items}
    if "unhealthy" in statuses:
        return "unhealthy"
    if "degraded" in statuses:
        return "degraded"
    return "healthy"
