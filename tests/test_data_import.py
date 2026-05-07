from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.data import CSVDataProvider
from src.data.data_import import import_csv_file, list_csv_files, preview_csv_file, validate_csv_for_import


def _english_csv(rows: int = 6) -> str:
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-02", periods=rows, freq="D"),
            "open": range(10, 10 + rows),
            "high": range(11, 11 + rows),
            "low": range(9, 9 + rows),
            "close": range(10, 10 + rows),
            "volume": range(1000, 1000 + rows),
            "amount": range(10000, 10000 + rows),
        }
    )
    return frame.to_csv(index=False)


def test_validate_csv_for_import_accepts_english_columns() -> None:
    validation = validate_csv_for_import(_english_csv(), "510300")

    assert validation.valid is True
    assert validation.symbol == "510300"
    assert validation.row_count == 6
    assert "close" in validation.columns


def test_validate_csv_for_import_accepts_chinese_columns() -> None:
    content = "\n".join(
        [
            "日期,开盘,最高,最低,收盘,成交量,成交额",
            "2024-01-02,10,11,9,10.5,1000,10000",
            "2024-01-03,11,12,10,11.5,1100,11000",
        ]
    )

    validation = validate_csv_for_import(content.encode("utf-8"), "510500")

    assert validation.valid is True
    assert validation.row_count == 2
    assert list(validation.normalized.columns) == ["open", "high", "low", "close", "volume", "amount"]


def test_validate_csv_for_import_rejects_missing_close() -> None:
    content = "date,open,high,low,volume\n2024-01-02,10,11,9,1000\n"

    validation = validate_csv_for_import(content, "510300")

    assert validation.valid is False
    assert any("close" in error for error in validation.errors)


def test_validate_csv_for_import_rejects_empty_content() -> None:
    validation = validate_csv_for_import("", "510300")

    assert validation.valid is False
    assert validation.errors


def test_validate_csv_for_import_returns_first_five_preview_rows() -> None:
    validation = validate_csv_for_import(_english_csv(rows=8), "510300")

    assert validation.valid is True
    assert len(validation.preview) == 5
    assert "date" in validation.preview.columns


def test_import_csv_file_writes_standardized_csv(tmp_path: Path) -> None:
    path = import_csv_file(_english_csv(), "510300", tmp_path)

    written = pd.read_csv(path)
    assert path == tmp_path / "510300.csv"
    assert {"date", "open", "high", "low", "close", "volume", "amount"}.issubset(written.columns)


def test_import_csv_file_can_be_read_by_csv_provider(tmp_path: Path) -> None:
    import_csv_file(_english_csv(), "510300", tmp_path)

    frame = CSVDataProvider(tmp_path).get_history(["510300"], date(2024, 1, 1), date(2024, 1, 31))["510300"]

    assert len(frame) == 6
    assert isinstance(frame.index, pd.DatetimeIndex)
    assert float(frame.iloc[0]["close"]) == 10


def test_import_csv_file_raises_when_file_exists_and_overwrite_false(tmp_path: Path) -> None:
    import_csv_file(_english_csv(), "510300", tmp_path)

    with pytest.raises(FileExistsError):
        import_csv_file(_english_csv(), "510300", tmp_path, overwrite=False)


def test_import_csv_file_overwrites_existing_file(tmp_path: Path) -> None:
    import_csv_file(_english_csv(rows=2), "510300", tmp_path)

    import_csv_file(_english_csv(rows=4), "510300", tmp_path, overwrite=True)

    assert len(pd.read_csv(tmp_path / "510300.csv")) == 4


def test_list_csv_files_returns_directory_metadata(tmp_path: Path) -> None:
    import_csv_file(_english_csv(rows=3), "510300", tmp_path)
    import_csv_file(_english_csv(rows=2), "510500", tmp_path)

    rows = list_csv_files(tmp_path)

    assert [row["symbol"] for row in rows] == ["510300", "510500"]
    assert rows[0]["row_count"] == 3
    assert "close" in rows[0]["columns"]


def test_preview_csv_file_returns_requested_row_count(tmp_path: Path) -> None:
    import_csv_file(_english_csv(rows=8), "510300", tmp_path)

    preview = preview_csv_file("510300", tmp_path, n_rows=3)

    assert len(preview) == 3
    assert "close" in preview.columns
