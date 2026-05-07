from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from src.market import MarketRule
from src.broker import SimulatedBroker
from src.paper_trading import PaperPortfolio, PaperTradingEngine, create_paper_session, list_paper_sessions, load_paper_session
from src.risk import PortfolioConstraintConfig
from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class StaticTargetStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="static_target",
        name="Static Target",
        description="test strategy",
        default_params={"weight": 1.0},
        param_schema={},
        required_data_fields=["close"],
        supported_frequencies=["daily"],
        asset_types=["etf"],
    )

    def generate_target_weights(self, market_data, current_date, symbols, params, state):
        weight = float(params.get("weight", 1.0))
        target = {symbol: weight / len(symbols) for symbol in symbols}
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights=target,
            signals=[Signal(symbol=symbol, score=1.0, selected=True, target_weight=target[symbol]) for symbol in symbols],
            reason="test",
        )


@dataclass
class FakeProvider:
    data: dict[str, pd.DataFrame]

    def get_history(self, symbols, start_date, end_date, *, adjust="qfq", use_cache=True):
        return {symbol: self.data[symbol] for symbol in symbols}


def _market_data() -> dict[str, pd.DataFrame]:
    index = pd.date_range("2024-01-01", periods=3, freq="D")
    return {
        "AAA": pd.DataFrame(
            {
                "open": [10.0, 10.0, 10.0],
                "high": [10.0, 10.0, 10.0],
                "low": [10.0, 10.0, 10.0],
                "close": [10.0, 10.0, 10.0],
                "volume": [100_000, 100_000, 100_000],
            },
            index=index,
        )
    }


def test_paper_portfolio_buy_updates_cash_and_positions() -> None:
    portfolio = PaperPortfolio(cash=10_000)

    executions = portfolio.update_position(
        [{"symbol": "AAA", "adjusted_size": 100, "price": 10.0, "total_fee": 1.0, "status": "filled"}],
        {"AAA": 10.0},
    )

    assert portfolio.positions["AAA"] == 100
    assert portfolio.cash == 8_999
    assert executions[0]["value"] == 1_000


def test_paper_portfolio_sell_updates_cash_and_removes_position() -> None:
    portfolio = PaperPortfolio(cash=0, positions={"AAA": 100})

    portfolio.update_position(
        [{"symbol": "AAA", "adjusted_size": -100, "price": 11.0, "total_fee": 2.0, "status": "filled"}],
        {"AAA": 11.0},
    )

    assert portfolio.positions == {}
    assert portfolio.cash == 1_098


def test_paper_portfolio_value_weights_and_equity_record() -> None:
    portfolio = PaperPortfolio(cash=5_000, positions={"AAA": 100})

    assert portfolio.get_portfolio_value({"AAA": 10.0}) == 6_000
    assert portfolio.get_weights({"AAA": 10.0})["AAA"] == 1_000 / 6_000
    record = portfolio.record_equity("2024-01-02", {"AAA": 10.0})
    assert record["value"] == 6_000
    assert portfolio.equity_history[0]["date"] == "2024-01-02"


def test_paper_portfolio_save_and_load(tmp_path) -> None:
    portfolio = PaperPortfolio(cash=1_000, positions={"AAA": 10})
    path = tmp_path / "portfolio.json"

    portfolio.save(path)
    loaded = PaperPortfolio.load(path)

    assert loaded.cash == 1_000
    assert loaded.positions == {"AAA": 10.0}


def test_create_and_load_paper_session(tmp_path) -> None:
    session = create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        commission=0.0,
        start_date="2024-01-01",
        root_dir=tmp_path,
        session_id="session_1",
    )

    loaded = load_paper_session("session_1", tmp_path)

    assert session.config_path.exists()
    assert loaded.strategy_id == "static_target"
    assert loaded.load_portfolio().cash == 10_000


def test_list_paper_sessions_reads_metadata(tmp_path) -> None:
    create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        commission=0.0,
        start_date="2024-01-01",
        root_dir=tmp_path,
        session_id="session_1",
    )

    sessions = list_paper_sessions(tmp_path)

    assert sessions.iloc[0]["session_id"] == "session_1"
    assert sessions.iloc[0]["status"] == "running"


def test_paper_trading_engine_single_day_run_persists_state(tmp_path) -> None:
    session = create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        commission=0.0,
        start_date="2024-01-01",
        market_rule=MarketRule(lot_size=100),
        root_dir=tmp_path,
        session_id="session_1",
    )
    engine = PaperTradingEngine(sessions_dir=tmp_path, data_provider=FakeProvider(_market_data()))

    result = engine.run_daily(session, run_date=date(2024, 1, 3), strategy=StaticTargetStrategy())

    loaded = load_paper_session("session_1", tmp_path)
    portfolio = loaded.load_portfolio()
    assert result.orders.iloc[0]["symbol"] == "AAA"
    assert result.orders.iloc[0]["oms_status"] == "FILLED"
    assert result.orders.iloc[0]["order_id"]
    assert portfolio.positions["AAA"] == 1000
    assert loaded.trades_path.exists()
    assert loaded.equity_curve_path.exists()
    assert loaded.daily_log_path.exists()


def test_paper_trading_engine_uses_simulated_broker(tmp_path) -> None:
    session = create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        commission=0.0,
        start_date="2024-01-01",
        market_rule=MarketRule(lot_size=100),
        root_dir=tmp_path,
        session_id="session_1",
    )
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"AAA": 10.0})
    engine = PaperTradingEngine(sessions_dir=tmp_path, data_provider=FakeProvider(_market_data()), broker_adapter=broker)

    result = engine.run_daily(session, run_date=date(2024, 1, 3), strategy=StaticTargetStrategy())

    assert result.orders.iloc[0]["oms_status"] == "FILLED"
    assert broker.get_positions()["AAA"].quantity == 1000


def test_paper_trading_engine_applies_risk_constraints(tmp_path) -> None:
    session = create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        start_date="2024-01-01",
        market_rule=MarketRule(lot_size=100),
        portfolio_constraints=PortfolioConstraintConfig(enabled=True, max_position_weight=0.5, min_cash_weight=0.0),
        root_dir=tmp_path,
        session_id="session_1",
    )
    engine = PaperTradingEngine(sessions_dir=tmp_path, data_provider=FakeProvider(_market_data()))

    result = engine.run_daily(session, run_date="2024-01-03", strategy=StaticTargetStrategy())

    assert result.constrained_weights["AAA"] == 0.5
    assert result.orders.iloc[0]["adjusted_size"] == 500


def test_paper_trading_engine_rejects_paused_session(tmp_path) -> None:
    session = create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        root_dir=tmp_path,
        session_id="session_1",
    )
    session.update_status("paused")
    engine = PaperTradingEngine(sessions_dir=tmp_path, data_provider=FakeProvider(_market_data()))

    try:
        engine.run_daily(session, run_date="2024-01-03", strategy=StaticTargetStrategy())
    except ValueError as exc:
        assert "not running" in str(exc)
    else:
        raise AssertionError("paused session should not run")
