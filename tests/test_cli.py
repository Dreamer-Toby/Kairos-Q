from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

import cli


def _config_path(tmp_path: Path, payload: dict | None = None) -> Path:
    config = payload or {
        "strategy_id": "buy_and_hold",
        "symbols": ["510300"],
        "start_date": "2024-01-01",
        "end_date": "2024-01-05",
        "strategy_params": {"lookback": 20},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    return path


def _grid_path(tmp_path: Path, payload: dict | None = None) -> Path:
    path = tmp_path / "grid.json"
    path.write_text(json.dumps(payload or {"strategy_params.lookback": [20, 60]}), encoding="utf-8")
    return path


def test_cli_help_outputs_subcommands(capsys) -> None:
    code = cli.main(["--help"])
    captured = capsys.readouterr()

    assert code == 0
    assert "backtest" in captured.out
    assert "grid-preview" in captured.out


def test_apply_overrides_supports_dotted_path_and_json_values() -> None:
    config = {"strategy_params": {"lookback": 20}, "symbols": ["510300"]}

    result = cli.apply_overrides(config, ["strategy_params.lookback=60", 'symbols=["510300","510500"]'])

    assert result["strategy_params"]["lookback"] == 60
    assert result["symbols"] == ["510300", "510500"]


def test_validate_config_json_output_and_output_file(tmp_path: Path, capsys) -> None:
    config = _config_path(tmp_path)
    output = tmp_path / "result.json"

    code = cli.main(["validate-config", "--config", str(config), "--set", "strategy_params.lookback=60", "--output", str(output)])
    captured = capsys.readouterr()

    assert code == 0
    assert json.loads(captured.out)["ok"] is True
    written = json.loads(output.read_text(encoding="utf-8"))
    assert written["config"]["strategy_params"]["lookback"] == 60


def test_grid_preview_returns_total_runs(tmp_path: Path, capsys) -> None:
    grid = _grid_path(tmp_path, {"a": [1, 2], "b": ["x", "y", "z"]})

    code = cli.main(["grid-preview", "--grid", str(grid)])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["preview"]["total_runs"] == 6


def test_bad_grid_returns_nonzero_and_json_error(tmp_path: Path, capsys) -> None:
    grid = tmp_path / "bad_grid.json"
    grid.write_text('{"a": "not-list"}', encoding="utf-8")

    code = cli.main(["grid-preview", "--grid", str(grid)])
    payload = json.loads(capsys.readouterr().err)

    assert code != 0
    assert payload["ok"] is False
    assert "必须是 list" in payload["error"]


def test_missing_required_argument_returns_stable_error(capsys) -> None:
    code = cli.main(["backtest"])
    payload = json.loads(capsys.readouterr().err)

    assert code == 2
    assert payload["ok"] is False
    assert "--config" in payload["error"]


def test_invalid_set_returns_nonzero(tmp_path: Path, capsys) -> None:
    config = _config_path(tmp_path)

    code = cli.main(["validate-config", "--config", str(config), "--set", "bad"])
    payload = json.loads(capsys.readouterr().err)

    assert code != 0
    assert "KEY=VALUE" in payload["error"]


def test_backtest_calls_payload_and_export(monkeypatch, tmp_path: Path, capsys) -> None:
    config = _config_path(tmp_path)
    calls: dict[str, object] = {}

    @dataclass
    class FakePayload:
        strategy_id: str = "buy_and_hold"
        config: dict = None
        result: object = None
        performance_summary: dict = None
        benchmark: object = None
        rebalance_audit: object = None
        data_quality: object = None
        report_path: object = None

    def fake_run_backtest_payload(run_config):
        calls["config"] = run_config
        return FakePayload(config=run_config, result=SimpleNamespace(), performance_summary={"total_return": 0.1})

    def fake_export_backtest_run(**kwargs):
        calls["export"] = kwargs
        run_dir = Path(kwargs["base_dir"]) / "fake_run"
        run_dir.mkdir(parents=True, exist_ok=True)
        return run_dir

    monkeypatch.setattr(cli, "run_backtest_payload", fake_run_backtest_payload)
    monkeypatch.setattr(cli, "export_backtest_run", fake_export_backtest_run)

    code = cli.main(["backtest", "--config", str(config), "--runs-dir", str(tmp_path / "runs"), "--set", "strategy_params.lookback=99"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["run_id"] == "fake_run"
    assert calls["config"]["strategy_params"]["lookback"] == 99
    assert "export" in calls


def test_batch_calls_run_batch(monkeypatch, tmp_path: Path, capsys) -> None:
    config = _config_path(tmp_path)
    grid = _grid_path(tmp_path)
    calls: dict[str, object] = {}

    def fake_run_batch(**kwargs):
        calls.update(kwargs)
        return SimpleNamespace(
            batch_id="batch_001",
            batch_dir=tmp_path / "batches" / "batch_001",
            metadata={"total_runs": 2, "succeeded_runs": 2, "failed_runs": 0},
            summary=pd.DataFrame([{"run_id": "r1", "status": "ok"}]),
            warnings=[],
        )

    monkeypatch.setattr(cli, "run_batch", fake_run_batch)

    code = cli.main(["batch", "--config", str(config), "--grid", str(grid), "--runs-dir", str(tmp_path / "runs"), "--batches-dir", str(tmp_path / "batches")])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["batch_id"] == "batch_001"
    assert calls["parameter_grid"] == {"strategy_params.lookback": [20, 60]}


def test_index_reads_fake_run_artifact(tmp_path: Path, capsys) -> None:
    run_dir = tmp_path / "runs" / "20240101_000000_buy_and_hold"
    run_dir.mkdir(parents=True)
    (run_dir / "config.json").write_text(
        json.dumps({"strategy_id": "buy_and_hold", "symbols": ["510300"], "start_date": "2024-01-01", "end_date": "2024-01-05"}),
        encoding="utf-8",
    )
    (run_dir / "performance_summary.json").write_text(json.dumps({"total_return": 0.1, "sharpe": 1.2}), encoding="utf-8")
    pd.DataFrame().to_csv(run_dir / "orders.csv", index=False)
    pd.DataFrame().to_csv(run_dir / "rebalances.csv", index=False)

    code = cli.main(["index", "--runs-dir", str(tmp_path / "runs")])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["run_count"] == 1
    assert payload["runs"][0]["run_id"] == "20240101_000000_buy_and_hold"


def test_report_outputs_json_from_fake_builder(monkeypatch, tmp_path: Path, capsys) -> None:
    class FakeReport:
        run_id = "fake_run"

        def to_dict(self):
            return {"run_id": "fake_run", "performance_summary": {"total_return": 0.1}}

    monkeypatch.setattr(cli, "build_run_report", lambda runs_dir, run_id: FakeReport())

    code = cli.main(["report", "--runs-dir", str(tmp_path / "runs"), "--run-id", "fake_run"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["report"]["run_id"] == "fake_run"


def test_quiet_suppresses_success_stdout(tmp_path: Path, capsys) -> None:
    config = _config_path(tmp_path)

    code = cli.main(["validate-config", "--config", str(config), "--quiet"])
    captured = capsys.readouterr()

    assert code == 0
    assert captured.out == ""
