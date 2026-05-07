from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Callable

from src.config import CONFIGS_DIR
from src.logging import get_logger
from src.scheduler.tasks import TASK_REGISTRY, run_task


SCHEDULER_CONFIG_PATH = CONFIGS_DIR / "scheduler.json"


@dataclass(frozen=True)
class ScheduledJobInfo:
    job_id: str
    task: str
    trigger: str
    next_run_time: str | None


class TaskScheduler:
    def __init__(self, *, config_path: Path | str = SCHEDULER_CONFIG_PATH, task_registry: dict[str, Callable[..., Any]] | None = None) -> None:
        self.config_path = Path(config_path)
        self.task_registry = task_registry or TASK_REGISTRY
        self.logger = get_logger(__name__)
        self.last_results: dict[str, dict[str, Any]] = {}
        self._scheduler = _build_background_scheduler()

    def load_config(self) -> dict[str, Any]:
        if not self.config_path.exists():
            return {"jobs": []}
        try:
            payload = json.loads(self.config_path.read_text(encoding="utf-8"))
        except Exception:
            return {"jobs": []}
        return payload if isinstance(payload, dict) else {"jobs": []}

    def register_from_config(self, config: dict[str, Any] | None = None) -> list[ScheduledJobInfo]:
        payload = config or self.load_config()
        jobs = payload.get("jobs") if isinstance(payload.get("jobs"), list) else []
        infos: list[ScheduledJobInfo] = []
        for item in jobs:
            if not isinstance(item, dict) or not item.get("enabled", True):
                continue
            infos.append(self.add_job(item))
        return infos

    def add_job(self, job_config: dict[str, Any]) -> ScheduledJobInfo:
        task_name = str(job_config["task"])
        if task_name not in self.task_registry:
            raise KeyError(f"未知调度任务: {task_name}")
        job_id = str(job_config.get("id") or task_name)
        trigger = str(job_config.get("trigger", "interval"))
        kwargs = dict(job_config.get("kwargs") or {})
        func = lambda task_name=task_name, kwargs=kwargs, job_id=job_id: self._execute_job(job_id, task_name, kwargs)
        if self._scheduler is not None:
            if trigger == "cron":
                self._scheduler.add_job(func, "cron", id=job_id, replace_existing=True, **dict(job_config.get("schedule") or {}))
            else:
                self._scheduler.add_job(func, "interval", id=job_id, replace_existing=True, **dict(job_config.get("schedule") or {"minutes": 60}))
            job = self._scheduler.get_job(job_id)
            next_run = getattr(job, "next_run_time", None)
        else:
            next_run = None
        return ScheduledJobInfo(job_id=job_id, task=task_name, trigger=trigger, next_run_time=str(next_run) if next_run else None)

    def execute_now(self, task_name: str, **kwargs: Any) -> dict[str, Any]:
        return self._execute_job(f"manual_{task_name}", task_name, kwargs)

    def start(self) -> None:
        if self._scheduler is not None and not self._scheduler.running:
            self._scheduler.start()
            self.logger.info("scheduler_started")

    def shutdown(self) -> None:
        if self._scheduler is not None and self._scheduler.running:
            self._scheduler.shutdown(wait=False)
            self.logger.info("scheduler_shutdown")

    def list_jobs(self) -> list[dict[str, Any]]:
        if self._scheduler is None:
            return []
        rows = []
        for job in self._scheduler.get_jobs():
            rows.append({"job_id": job.id, "next_run_time": str(job.next_run_time), "trigger": str(job.trigger), "last_result": self.last_results.get(job.id)})
        return rows

    def _execute_job(self, job_id: str, task_name: str, kwargs: dict[str, Any]) -> dict[str, Any]:
        if task_name not in self.task_registry:
            raise KeyError(f"未知调度任务: {task_name}")
        self.logger.info("scheduler_job_start id=%s task=%s", job_id, task_name)
        result = run_task(task_name, self.task_registry[task_name], **kwargs)
        result["finished_at"] = datetime.now().isoformat(timespec="seconds")
        self.last_results[job_id] = result
        return result


def load_scheduler_config(path: Path | str = SCHEDULER_CONFIG_PATH) -> dict[str, Any]:
    return TaskScheduler(config_path=path).load_config()


def _build_background_scheduler() -> Any | None:
    try:
        from apscheduler.schedulers.background import BackgroundScheduler

        return BackgroundScheduler()
    except Exception:
        return None
