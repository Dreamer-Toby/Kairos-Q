from __future__ import annotations

import argparse
import json
import sys
import traceback
from copy import deepcopy
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

from src.analysis.run_exporter import export_backtest_run
from src.analysis.run_index import build_run_index
from src.analysis.run_report import build_run_report, export_run_report_markdown
from src.config import BATCHES_DIR, RUNS_DIR, ensure_project_dirs
from src.experiments.backtest_payload import run_backtest_payload
from src.experiments.batch_runner import run_batch
from src.experiments.parameter_grid import parameter_grid_preview, parse_parameter_grid


class CliError(RuntimeError):
    def __init__(self, message: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.exit_code = int(exit_code)


class CliArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliError(message, exit_code=2)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except CliError as exc:
        _emit_error(str(exc), None, exit_code=exc.exit_code)
        return exc.exit_code
    except SystemExit as exc:
        return int(exc.code or 0)
    try:
        if not hasattr(args, "handler"):
            parser.print_help()
            return 0
        ensure_project_dirs()
        payload = args.handler(args)
        _emit_success(payload, args)
        return 0
    except CliError as exc:
        _emit_error(str(exc), _args_from_parser(parser, argv), exit_code=exc.exit_code)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - CLI must return stable errors by default.
        args = _args_from_parser(parser, argv)
        if getattr(args, "debug", False):
            traceback.print_exc(file=sys.stderr)
        _emit_error(str(exc), args, exit_code=1)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = CliArgumentParser(description="Kairos-Q headless CLI")
    subparsers = parser.add_subparsers(dest="command", parser_class=CliArgumentParser)

    backtest = subparsers.add_parser("backtest", parents=[_common_parser(), _override_parser()], help="Run one backtest from JSON config")
    backtest.add_argument("--config", required=True, help="Backtest base config JSON")
    backtest.add_argument("--runs-dir", default=str(RUNS_DIR), help="Run artifacts directory")
    backtest.set_defaults(handler=handle_backtest)

    batch = subparsers.add_parser("batch", parents=[_common_parser(), _override_parser()], help="Run a parameter-grid batch")
    batch.add_argument("--config", required=True, help="Batch base config JSON")
    batch.add_argument("--grid", required=True, help="Parameter grid JSON")
    batch.add_argument("--runs-dir", default=str(RUNS_DIR), help="Run artifacts directory")
    batch.add_argument("--batches-dir", default=str(BATCHES_DIR), help="Batch artifacts directory")
    batch.set_defaults(handler=handle_batch)

    validate = subparsers.add_parser("validate-config", parents=[_common_parser(), _override_parser()], help="Validate config and optional grid")
    validate.add_argument("--config", required=True, help="Base config JSON")
    validate.add_argument("--grid", help="Optional parameter grid JSON")
    validate.set_defaults(handler=handle_validate_config)

    grid = subparsers.add_parser("grid-preview", parents=[_common_parser()], help="Preview a parameter grid")
    grid.add_argument("--grid", required=True, help="Parameter grid JSON")
    grid.set_defaults(handler=handle_grid_preview)

    report = subparsers.add_parser("report", parents=[_common_parser()], help="Build a run report from artifacts")
    report.add_argument("--run-id", required=True, help="Run id under runs-dir")
    report.add_argument("--runs-dir", default=str(RUNS_DIR), help="Run artifacts directory")
    report.set_defaults(handler=handle_report)

    index = subparsers.add_parser("index", parents=[_common_parser()], help="Build run index from artifacts")
    index.add_argument("--runs-dir", default=str(RUNS_DIR), help="Run artifacts directory")
    index.set_defaults(handler=handle_index)
    return parser


def handle_backtest(args: argparse.Namespace) -> dict[str, Any]:
    config = _load_config(args.config)
    config = apply_overrides(config, args.set_values)
    _validate_backtest_config(config)
    payload = run_backtest_payload(config)
    run_dir = export_backtest_run(
        base_dir=Path(args.runs_dir),
        strategy_id=payload.strategy_id,
        config=payload.config,
        result=payload.result,
        performance_summary=payload.performance_summary,
        benchmark=payload.benchmark,
        rebalance_audit=payload.rebalance_audit,
        data_quality=payload.data_quality,
        report_path=payload.report_path,
    )
    return {
        "ok": True,
        "command": "backtest",
        "run_id": run_dir.name,
        "run_dir": str(run_dir),
        "strategy_id": payload.strategy_id,
        "performance_summary": payload.performance_summary,
    }


def handle_batch(args: argparse.Namespace) -> dict[str, Any]:
    config = apply_overrides(_load_config(args.config), args.set_values)
    _validate_backtest_config(config)
    grid = _load_grid(args.grid)
    result = run_batch(
        base_config=config,
        parameter_grid=grid,
        run_callable=run_backtest_payload,
        runs_dir=Path(args.runs_dir),
        batches_dir=Path(args.batches_dir),
    )
    return {
        "ok": True,
        "command": "batch",
        "batch_id": result.batch_id,
        "batch_dir": str(result.batch_dir),
        "metadata": result.metadata,
        "summary": result.summary.to_dict(orient="records"),
        "warnings": result.warnings,
    }


def handle_validate_config(args: argparse.Namespace) -> dict[str, Any]:
    config = apply_overrides(_load_config(args.config), args.set_values)
    _validate_backtest_config(config)
    payload: dict[str, Any] = {"ok": True, "command": "validate-config", "config": config}
    if args.grid:
        grid = _load_grid(args.grid)
        payload["grid_preview"] = parameter_grid_preview(grid)
    return payload


def handle_grid_preview(args: argparse.Namespace) -> dict[str, Any]:
    grid = _load_grid(args.grid)
    return {
        "ok": True,
        "command": "grid-preview",
        "grid": grid,
        "preview": parameter_grid_preview(grid),
    }


def handle_report(args: argparse.Namespace) -> dict[str, Any] | str:
    report = build_run_report(Path(args.runs_dir), args.run_id)
    if args.format == "text":
        return export_run_report_markdown(report, args.output if args.output else None)
    return {"ok": True, "command": "report", "report": report.to_dict()}


def handle_index(args: argparse.Namespace) -> dict[str, Any]:
    result = build_run_index(Path(args.runs_dir))
    return {
        "ok": True,
        "command": "index",
        "run_count": int(len(result.index)),
        "runs": result.index.to_dict(orient="records"),
        "warnings": result.warnings,
    }


def apply_overrides(config: Mapping[str, Any], set_values: Sequence[str] | None = None) -> dict[str, Any]:
    result = deepcopy(dict(config))
    for item in set_values or []:
        key, value = _parse_set_item(item)
        _set_path(result, key, value)
    return result


def _common_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--output", help="Write machine-readable result to file")
    parser.add_argument("--format", choices=["json", "text"], default="json", help="Output format")
    parser.add_argument("--quiet", action="store_true", help="Suppress successful stdout")
    parser.add_argument("--debug", action="store_true", help="Print traceback for unexpected errors")
    return parser


def _override_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--set", action="append", default=[], dest="set_values", metavar="KEY=VALUE", help="Override config value by dotted path")
    return parser


def _load_config(path: str | Path) -> dict[str, Any]:
    payload = _load_json_file(path, label="config")
    if not isinstance(payload, dict):
        raise CliError("config 必须是 JSON object。")
    return payload


def _load_grid(path: str | Path) -> dict[str, list[Any]]:
    try:
        return parse_parameter_grid(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CliError(f"grid 文件不存在: {path}") from exc
    except OSError as exc:
        raise CliError(f"grid 文件读取失败: {path}: {exc}") from exc
    except ValueError as exc:
        raise CliError(str(exc)) from exc


def _load_json_file(path: str | Path, *, label: str) -> Any:
    source = Path(path)
    try:
        return json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CliError(f"{label} 文件不存在: {source}") from exc
    except json.JSONDecodeError as exc:
        raise CliError(f"{label} JSON 格式错误: {exc.msg}") from exc
    except OSError as exc:
        raise CliError(f"{label} 文件读取失败: {source}: {exc}") from exc


def _validate_backtest_config(config: Mapping[str, Any]) -> None:
    missing = [key for key in ["strategy_id", "symbols", "start_date", "end_date"] if key not in config]
    if missing:
        raise CliError(f"config 缺少必需字段: {', '.join(missing)}")
    if not isinstance(config.get("symbols"), list) or not config.get("symbols"):
        raise CliError("config.symbols 必须是非空 list。")
    if "strategy_params" in config and not isinstance(config["strategy_params"], dict):
        raise CliError("config.strategy_params 必须是 JSON object。")


def _parse_set_item(item: str) -> tuple[str, Any]:
    if "=" not in item:
        raise CliError(f"无效 --set，必须是 KEY=VALUE: {item}")
    key, raw = item.split("=", 1)
    key = key.strip()
    if not key or key.startswith(".") or key.endswith(".") or ".." in key:
        raise CliError(f"无效 --set 路径: {key}")
    return key, _parse_value(raw)


def _parse_value(raw: str) -> Any:
    text = raw.strip()
    if text == "":
        return ""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return raw


def _set_path(config: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cursor = config
    for part in parts[:-1]:
        if not part:
            raise CliError(f"无效覆盖路径: {path}")
        child = cursor.get(part)
        if child is None:
            child = {}
            cursor[part] = child
        if not isinstance(child, dict):
            raise CliError(f"无法覆盖路径 {path}: {part} 不是 object")
        cursor = child
    leaf = parts[-1]
    if not leaf:
        raise CliError(f"无效覆盖路径: {path}")
    cursor[leaf] = value


def _emit_success(payload: dict[str, Any] | str, args: argparse.Namespace) -> None:
    text = _format_payload(payload, args.format)
    if args.output and not (args.command == "report" and args.format == "text"):
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    if not args.quiet:
        print(text)


def _emit_error(message: str, args: argparse.Namespace | None, *, exit_code: int) -> None:
    fmt = getattr(args, "format", "json") if args is not None else "json"
    payload = {"ok": False, "error": message, "exit_code": int(exit_code)}
    print(_format_payload(payload, fmt), file=sys.stderr)


def _format_payload(payload: dict[str, Any] | str, fmt: str) -> str:
    if fmt == "text":
        if isinstance(payload, str):
            return payload
        return _text_summary(payload)
    if isinstance(payload, str):
        return json.dumps({"ok": True, "text": payload}, ensure_ascii=False, indent=2)
    return json.dumps(_json_safe(payload), ensure_ascii=False, indent=2)


def _text_summary(payload: Mapping[str, Any]) -> str:
    command = payload.get("command", "result")
    if command == "backtest":
        return f"backtest ok run_id={payload.get('run_id')} run_dir={payload.get('run_dir')}"
    if command == "batch":
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        return (
            f"batch ok batch_id={payload.get('batch_id')} total={metadata.get('total_runs')} "
            f"succeeded={metadata.get('succeeded_runs')} failed={metadata.get('failed_runs')}"
        )
    if command == "validate-config":
        return "config valid"
    if command == "grid-preview":
        preview = payload.get("preview") if isinstance(payload.get("preview"), dict) else {}
        return f"grid total_runs={preview.get('total_runs')}"
    if command == "index":
        return f"index run_count={payload.get('run_count')}"
    return json.dumps(_json_safe(payload), ensure_ascii=False)


def _json_safe(value: Any) -> Any:
    if is_dataclass(value):
        return _json_safe(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.DataFrame):
        return value.to_dict(orient="records")
    if isinstance(value, pd.Series):
        return value.to_dict()
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if pd.isna(value) if isinstance(value, float) else False:
        return None
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value


def _args_from_parser(parser: argparse.ArgumentParser, argv: Sequence[str] | None) -> argparse.Namespace | None:
    try:
        return parser.parse_args(argv)
    except SystemExit:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
