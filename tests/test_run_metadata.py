from __future__ import annotations

from pathlib import Path

from src.analysis import build_run_index, load_run_metadata, save_run_metadata, update_run_metadata
from src.analysis.run_metadata import RunMetadataRecord
from tests.run_fake_helpers import write_fake_run


def test_run_metadata_defaults_when_file_missing(tmp_path: Path) -> None:
    run_dir = write_fake_run(tmp_path, "20240101_120000_missing_meta")

    bundle = load_run_metadata(run_dir)
    index = build_run_index(tmp_path).index

    assert bundle.run_id == "20240101_120000_missing_meta"
    assert bundle.title == ""
    assert bundle.metadata_status == "missing"
    row = index.iloc[0]
    assert row["metadata_status"] == "missing"
    assert row["title"] == ""


def test_run_metadata_save_and_update_round_trip(tmp_path: Path) -> None:
    run_dir = write_fake_run(tmp_path, "20240101_120000_meta")

    saved = save_run_metadata(
        run_dir,
        RunMetadataRecord(
            run_id="20240101_120000_meta",
            title="Baseline",
            notes="first note",
            tags=["etf", "momentum"],
            favorite=True,
            archived=False,
        ),
    )
    updated = update_run_metadata(run_dir, {"notes": "updated", "tags": "baseline, test", "archived": True})

    assert (run_dir / "metadata.json").exists()
    assert saved.created_at is not None
    assert updated.updated_at is not None
    assert updated.title == "Baseline"
    assert updated.notes == "updated"
    assert updated.tags == ["baseline", "test"]
    assert updated.favorite is True
    assert updated.archived is True


def test_run_index_includes_metadata_and_run_score(tmp_path: Path) -> None:
    write_fake_run(
        tmp_path,
        "20240101_120000_favorite",
        annual_return=0.2,
        max_drawdown=-0.05,
        sharpe=1.0,
        metadata={"title": "Favorite", "tags": ["baseline"], "favorite": True},
    )
    write_fake_run(
        tmp_path,
        "20240102_120000_archived",
        metadata={"title": "Archived", "tags": ["old"], "archived": True},
    )

    index = build_run_index(tmp_path).index

    favorite = index[index["run_id"] == "20240101_120000_favorite"].iloc[0]
    archived = index[index["run_id"] == "20240102_120000_archived"].iloc[0]
    assert favorite["title"] == "Favorite"
    assert favorite["tags"] == "baseline"
    assert bool(favorite["favorite"]) is True
    assert favorite["run_score"] == 0.2 - 0.05 + 0.5
    assert bool(archived["archived"]) is True
