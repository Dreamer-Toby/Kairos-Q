from __future__ import annotations

import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Iterable


LOG_FORMAT = "[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_CONFIGURED_LOGGERS: set[str] = set()


def configure_logging(
    *,
    log_dir: Path | str | None = None,
    level: int | str = logging.INFO,
    console: bool = True,
    retention_days: int = 30,
) -> None:
    """Configure the root project logger."""

    directory = Path(log_dir) if log_dir is not None else _default_logs_dir()
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("quant_trading")
    logger.setLevel(_level(level))
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    file_handler = TimedRotatingFileHandler(
        directory / "quant_trading.log",
        when="midnight",
        interval=1,
        backupCount=int(retention_days),
        encoding="utf-8",
    )
    file_handler.setLevel(_level(level))
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    if console:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(_level(level))
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)


def get_logger(name: str) -> logging.Logger:
    """Return a project logger with file and console handlers configured."""

    if "quant_trading" not in _CONFIGURED_LOGGERS:
        configure_logging()
        _CONFIGURED_LOGGERS.add("quant_trading")
    normalized = name if name.startswith("quant_trading") else f"quant_trading.{name}"
    return logging.getLogger(normalized)


def read_recent_logs(
    *,
    log_dir: Path | str | None = None,
    limit: int = 200,
    min_level: str | None = None,
) -> list[str]:
    path = (Path(log_dir) if log_dir is not None else _default_logs_dir()) / "quant_trading.log"
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    if min_level:
        allowed = _allowed_levels(min_level)
        lines = [line for line in lines if any(f"[{level}]" in line for level in allowed)]
    return lines[-int(limit) :]


def _level(value: int | str) -> int:
    if isinstance(value, int):
        return value
    return int(getattr(logging, str(value).upper(), logging.INFO))


def _allowed_levels(min_level: str) -> Iterable[str]:
    order = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    start = order.index(min_level.upper()) if min_level.upper() in order else 0
    return order[start:]


def _default_logs_dir() -> Path:
    try:
        from src.config import LOGS_DIR

        return LOGS_DIR
    except Exception:
        return Path("logs")
