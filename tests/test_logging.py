from __future__ import annotations

import json
import logging

from src.logging import AuditLogger, configure_logging, get_logger, read_recent_audit_events, read_recent_logs


def _flush_project_handlers() -> None:
    for handler in logging.getLogger("quant_trading").handlers:
        handler.flush()


def test_logger_writes_to_file(tmp_path) -> None:
    configure_logging(log_dir=tmp_path, console=False)
    logger = get_logger("tests.logging")

    logger.info("hello structured log")
    _flush_project_handlers()

    log_file = tmp_path / "quant_trading.log"
    assert log_file.exists()
    assert "hello structured log" in log_file.read_text(encoding="utf-8")


def test_read_recent_logs_filters_by_level(tmp_path) -> None:
    configure_logging(log_dir=tmp_path, console=False)
    logger = get_logger("tests.levels")

    logger.info("info message")
    logger.error("error message")
    _flush_project_handlers()

    lines = read_recent_logs(log_dir=tmp_path, min_level="ERROR", limit=10)
    assert len(lines) == 1
    assert "[ERROR]" in lines[0]
    assert "error message" in lines[0]


def test_logger_level_blocks_lower_messages(tmp_path) -> None:
    configure_logging(log_dir=tmp_path, level=logging.WARNING, console=False)
    logger = get_logger("tests.warning")

    logger.info("hidden info")
    logger.warning("visible warning")
    _flush_project_handlers()

    content = (tmp_path / "quant_trading.log").read_text(encoding="utf-8")
    assert "visible warning" in content
    assert "hidden info" not in content


def test_audit_logger_writes_json_lines(tmp_path) -> None:
    audit = AuditLogger(tmp_path)

    path = audit.log_signal(date="2024-01-02", strategy_id="demo", target_weights={"510300": 1.0})

    record = json.loads(path.read_text(encoding="utf-8").strip())
    assert record["event_type"] == "signal_generated"
    assert record["strategy_id"] == "demo"
    assert record["target_weights"] == {"510300": 1.0}


def test_read_recent_audit_events_skips_bad_lines(tmp_path) -> None:
    audit = AuditLogger(tmp_path)
    path = audit.log_execution(date="2024-01-03", execution={"symbol": "510300", "size": 100})
    with path.open("a", encoding="utf-8") as handle:
        handle.write("{bad json}\n")

    events = read_recent_audit_events(tmp_path, limit=5)

    assert len(events) == 1
    assert events[0]["event_type"] == "execution_result"
