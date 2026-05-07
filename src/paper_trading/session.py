from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import date, datetime
import json
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from src.config import PAPER_TRADING_DIR
from src.paper_trading.portfolio import PaperPortfolio
from src.recovery import VersionTracker


@dataclass
class PaperTradingSession:
    session_id: str
    strategy_id: str
    symbols: list[str]
    start_date: str
    initial_capital: float
    commission: float = 0.0003
    status: str = "running"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    strategy_params: dict[str, Any] = field(default_factory=dict)
    data_provider_id: str = "akshare"
    adjust: str = "qfq"
    market_rule: dict[str, Any] = field(default_factory=dict)
    portfolio_constraints: dict[str, Any] = field(default_factory=dict)
    notes: str = ""
    session_dir: str | None = None

    @property
    def path(self) -> Path:
        if self.session_dir:
            return Path(self.session_dir)
        return PAPER_TRADING_DIR / self.session_id

    @property
    def config_path(self) -> Path:
        return self.path / "config.json"

    @property
    def portfolio_path(self) -> Path:
        return self.path / "portfolio_state.json"

    @property
    def trades_path(self) -> Path:
        return self.path / "trades.csv"

    @property
    def equity_curve_path(self) -> Path:
        return self.path / "equity_curve.csv"

    @property
    def daily_log_path(self) -> Path:
        return self.path / "daily_log.jsonl"

    def save(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        self.config_path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    def save_portfolio(self, portfolio: PaperPortfolio) -> None:
        portfolio.save(self.portfolio_path)
        equity = pd.DataFrame(portfolio.equity_history)
        if not equity.empty:
            equity.to_csv(self.equity_curve_path, index=False)

    def load_portfolio(self) -> PaperPortfolio:
        if self.portfolio_path.exists():
            return PaperPortfolio.load(self.portfolio_path)
        return PaperPortfolio(cash=self.initial_capital)

    def append_trades(self, rows: list[Mapping[str, Any]]) -> None:
        if not rows:
            return
        frame = pd.DataFrame(rows)
        self.path.mkdir(parents=True, exist_ok=True)
        frame.to_csv(self.trades_path, mode="a", index=False, header=not self.trades_path.exists())

    def append_daily_log(self, payload: Mapping[str, Any]) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        record = {"timestamp": datetime.now().isoformat(timespec="seconds"), **_jsonable(payload)}
        with self.daily_log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def update_status(self, status: str) -> None:
        self.status = str(status)
        self.save()

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["session_dir"] = str(self.path)
        return _jsonable(payload)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "PaperTradingSession":
        return cls(
            session_id=str(payload["session_id"]),
            strategy_id=str(payload["strategy_id"]),
            symbols=list(payload.get("symbols") or []),
            start_date=str(payload["start_date"]),
            initial_capital=float(payload["initial_capital"]),
            commission=float(payload.get("commission", 0.0003)),
            status=str(payload.get("status", "running")),
            created_at=str(payload.get("created_at") or datetime.now().isoformat(timespec="seconds")),
            strategy_params=dict(payload.get("strategy_params") or {}),
            data_provider_id=str(payload.get("data_provider_id", "akshare")),
            adjust=str(payload.get("adjust", "qfq")),
            market_rule=dict(payload.get("market_rule") or {}),
            portfolio_constraints=dict(payload.get("portfolio_constraints") or {}),
            notes=str(payload.get("notes") or ""),
            session_dir=str(payload.get("session_dir") or ""),
        )


def create_paper_session(
    *,
    strategy_id: str,
    symbols: list[str],
    initial_capital: float,
    commission: float = 0.0003,
    start_date: str | date | None = None,
    strategy_params: Mapping[str, Any] | None = None,
    data_provider_id: str = "akshare",
    adjust: str = "qfq",
    market_rule: Any | None = None,
    portfolio_constraints: Any | None = None,
    notes: str = "",
    root_dir: Path | str = PAPER_TRADING_DIR,
    session_id: str | None = None,
) -> PaperTradingSession:
    session_id = session_id or f"paper_{datetime.now():%Y%m%d_%H%M%S}"
    session_dir = Path(root_dir) / session_id
    session = PaperTradingSession(
        session_id=session_id,
        strategy_id=strategy_id,
        symbols=list(symbols),
        start_date=pd.Timestamp(start_date or date.today()).strftime("%Y-%m-%d"),
        initial_capital=float(initial_capital),
        commission=float(commission),
        strategy_params=dict(strategy_params or {}),
        data_provider_id=data_provider_id,
        adjust=adjust,
        market_rule=_dataclass_dict(market_rule),
        portfolio_constraints=_dataclass_dict(portfolio_constraints),
        notes=notes,
        session_dir=str(session_dir),
    )
    session.save()
    session.save_portfolio(PaperPortfolio(cash=float(initial_capital)))
    VersionTracker().write_version_info(session.path)
    return session


def load_paper_session(session_id: str, root_dir: Path | str = PAPER_TRADING_DIR) -> PaperTradingSession:
    config_path = Path(root_dir) / session_id / "config.json"
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    return PaperTradingSession.from_dict(payload)


def list_paper_sessions(root_dir: Path | str = PAPER_TRADING_DIR) -> pd.DataFrame:
    directory = Path(root_dir)
    rows: list[dict[str, Any]] = []
    if not directory.exists():
        return pd.DataFrame(columns=["session_id", "strategy_id", "status", "created_at", "current_value", "running_days"])
    for config_path in sorted(directory.glob("*/config.json")):
        try:
            session = PaperTradingSession.from_dict(json.loads(config_path.read_text(encoding="utf-8")))
            portfolio = session.load_portfolio()
            current_value = None
            if portfolio.equity_history:
                current_value = portfolio.equity_history[-1].get("value")
            running_days = 0
            if portfolio.equity_history:
                running_days = len({row.get("date") for row in portfolio.equity_history})
            rows.append(
                {
                    "session_id": session.session_id,
                    "strategy_id": session.strategy_id,
                    "symbols": ",".join(session.symbols),
                    "status": session.status,
                    "created_at": session.created_at,
                    "current_value": current_value,
                    "running_days": int(running_days),
                }
            )
        except Exception:
            continue
    return pd.DataFrame(rows)


def _dataclass_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, Mapping):
        return dict(value)
    return {}


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return pd.Timestamp(value).strftime("%Y-%m-%d") if not isinstance(value, datetime) else value.isoformat(timespec="seconds")
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value
