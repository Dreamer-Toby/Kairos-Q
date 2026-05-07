from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO, StringIO
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import CSV_DATA_DIR
from src.data.cleaning import normalize_ohlcv_frame, validate_ohlcv_frame


@dataclass
class ImportValidation:
    valid: bool
    symbol: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    preview: pd.DataFrame = field(default_factory=pd.DataFrame)
    row_count: int = 0
    columns: list[str] = field(default_factory=list)
    normalized: pd.DataFrame = field(default_factory=pd.DataFrame, repr=False)


def validate_csv_for_import(file_content: bytes | str, symbol: str) -> ImportValidation:
    symbol = str(symbol).strip()
    try:
        raw = _read_csv_content(file_content)
        normalized = normalize_ohlcv_frame(raw)
        validate_ohlcv_frame(normalized)
    except Exception as exc:  # noqa: BLE001 - validation should return errors instead of crashing UI.
        return ImportValidation(valid=False, symbol=symbol, errors=[str(exc)])
    return ImportValidation(
        valid=True,
        symbol=symbol,
        preview=normalized.reset_index().head(5),
        row_count=int(len(normalized)),
        columns=list(normalized.columns),
        normalized=normalized,
    )


def import_csv_file(
    file_content: bytes | str,
    symbol: str,
    csv_dir: Path | str = CSV_DATA_DIR,
    overwrite: bool = False,
) -> Path:
    validation = validate_csv_for_import(file_content, symbol)
    if not validation.valid:
        raise ValueError("; ".join(validation.errors))
    directory = Path(csv_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{validation.symbol}.csv"
    if path.exists() and not overwrite:
        raise FileExistsError(f"CSV 文件已存在: {path}")
    validation.normalized.to_csv(path, encoding="utf-8-sig")
    return path


def list_csv_files(csv_dir: Path | str = CSV_DATA_DIR) -> list[dict[str, Any]]:
    directory = Path(csv_dir)
    if not directory.exists():
        return []
    rows: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.csv")):
        row = {
            "symbol": path.stem,
            "file_path": str(path),
            "file_size_bytes": int(path.stat().st_size),
            "row_count": 0,
            "columns": [],
        }
        try:
            frame = pd.read_csv(path)
            row["row_count"] = int(len(frame))
            row["columns"] = [str(column) for column in frame.columns]
        except Exception as exc:  # noqa: BLE001
            row["columns"] = [f"read_error:{exc}"]
        rows.append(row)
    return rows


def preview_csv_file(symbol: str, csv_dir: Path | str = CSV_DATA_DIR, n_rows: int = 20) -> pd.DataFrame:
    path = Path(csv_dir) / f"{str(symbol).strip()}.csv"
    if not path.exists():
        raise FileNotFoundError(f"CSV 文件不存在: {path}")
    return pd.read_csv(path, nrows=int(n_rows))


def _read_csv_content(file_content: bytes | str) -> pd.DataFrame:
    if isinstance(file_content, bytes):
        if not file_content:
            raise ValueError("CSV 内容为空。")
        return pd.read_csv(BytesIO(file_content))
    if not str(file_content).strip():
        raise ValueError("CSV 内容为空。")
    return pd.read_csv(StringIO(str(file_content)))
