from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from src.strategies.create import create_strategy_skeleton


@pytest.fixture(autouse=True)
def _isolate_temp_src_imports():
    yield
    _clear_temp_src_modules()
    importlib.invalidate_caches()


def _make_project(tmp_path: Path) -> Path:
    (tmp_path / "src" / "strategies").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "src" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "strategies" / "__init__.py").write_text(
        "from src.strategies.registry import default_registry\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "strategies" / "base.py").write_text(
        (Path.cwd() / "src" / "strategies" / "base.py").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (tmp_path / "src" / "strategies" / "registry.py").write_text(
        """from __future__ import annotations


class StrategyRegistry:
    def __init__(self) -> None:
        self._strategies = {}

    def register(self, strategy_cls) -> None:
        self._strategies[strategy_cls.spec.strategy_id] = strategy_cls

    def ids(self):
        return self._strategies.keys()


def default_registry() -> StrategyRegistry:
    registry = StrategyRegistry()
    return registry
""",
        encoding="utf-8",
    )
    return tmp_path


def test_strategy_create_generates_strategy_and_test_files(tmp_path: Path) -> None:
    project = _make_project(tmp_path)

    paths = create_strategy_skeleton("my_new_strategy", project_root=project)

    assert paths["strategy"].exists()
    assert paths["test"].exists()
    assert "TODO" in paths["strategy"].read_text(encoding="utf-8")


def test_strategy_create_generated_content_can_import(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _make_project(tmp_path)
    create_strategy_skeleton("my_new_strategy", project_root=project)
    monkeypatch.syspath_prepend(str(project))
    _clear_temp_src_modules()

    module = importlib.import_module("src.strategies.my_new_strategy")

    assert hasattr(module, "MyNewStrategy")


def test_strategy_create_updates_registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = _make_project(tmp_path)
    create_strategy_skeleton("my_new_strategy", project_root=project)
    monkeypatch.syspath_prepend(str(project))
    _clear_temp_src_modules()

    registry = importlib.import_module("src.strategies.registry").default_registry()

    assert "my_new_strategy" in set(registry.ids())


def test_strategy_create_rejects_duplicate_name(tmp_path: Path) -> None:
    project = _make_project(tmp_path)
    create_strategy_skeleton("my_new_strategy", project_root=project)

    with pytest.raises(FileExistsError):
        create_strategy_skeleton("my_new_strategy", project_root=project)


def _clear_temp_src_modules() -> None:
    for name in list(sys.modules):
        if name == "src" or name.startswith("src.strategies"):
            sys.modules.pop(name, None)
