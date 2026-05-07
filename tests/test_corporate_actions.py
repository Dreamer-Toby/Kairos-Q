from __future__ import annotations

from pathlib import Path

from src.data.corporate_actions import (
    CORPORATE_ACTION_COLUMNS,
    CorporateActionLog,
    build_corporate_action_warnings,
)


def test_corporate_action_log_returns_empty_frame_with_columns(tmp_path: Path) -> None:
    log = CorporateActionLog(tmp_path / "market.duckdb")

    actions = log.list_actions()

    assert actions.empty
    assert list(actions.columns) == CORPORATE_ACTION_COLUMNS


def test_corporate_action_log_adds_and_filters_actions(tmp_path: Path) -> None:
    log = CorporateActionLog(tmp_path / "market.duckdb")
    log.add_action("AAA", "dividend", "2024-01-03", {"cash": 0.1})
    log.add_action("BBB", "split", "2024-02-01", {"ratio": "2:1"})

    actions = log.list_actions(symbol="AAA", start_date="2024-01-01", end_date="2024-01-31")

    assert len(actions) == 1
    row = actions.iloc[0]
    assert row["symbol"] == "AAA"
    assert row["action_type"] == "dividend"
    assert row["detail"] == {"cash": 0.1}


def test_corporate_action_log_persists_in_duckdb_file(tmp_path: Path) -> None:
    db_path = tmp_path / "market.duckdb"
    CorporateActionLog(db_path).add_action("AAA", "rename", "2024-01-10", {"new_name": "AAA ETF"})

    actions = CorporateActionLog(db_path).list_actions(symbol="AAA")

    assert len(actions) == 1
    assert actions.iloc[0]["detail"] == {"new_name": "AAA ETF"}


def test_build_corporate_action_warnings_returns_period_messages(tmp_path: Path) -> None:
    db_path = tmp_path / "market.duckdb"
    log = CorporateActionLog(db_path)
    log.add_action("AAA", "dividend", "2024-01-03", {"cash": 0.1})
    log.add_action("BBB", "split", "2024-03-01", {"ratio": "2:1"})

    warnings = build_corporate_action_warnings(["AAA", "BBB"], "2024-01-01", "2024-01-31", db_path=db_path)

    assert len(warnings) == 1
    assert "AAA 在 2024-01-03 发生 dividend 公司行为" in warnings[0]


def test_build_corporate_action_warnings_returns_empty_when_no_records(tmp_path: Path) -> None:
    warnings = build_corporate_action_warnings(["AAA"], "2024-01-01", "2024-01-31", db_path=tmp_path / "market.duckdb")

    assert warnings == []
