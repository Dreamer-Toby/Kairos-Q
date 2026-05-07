from __future__ import annotations

from datetime import datetime

from src.data.realtime import Quote
from src.oms import KillSwitch, RealTimeRiskController
from src.paper_trading import PaperPortfolio


class DummyNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, level: str, title: str, message: str, channel: str | None = None):
        self.sent.append((level, title, message))
        return {"level": level, "title": title, "message": message}


class DummyProvider:
    def __init__(self, quote: Quote) -> None:
        self.quote = quote
        self.callback = None
        self.started = False

    def on_quote(self, callback):
        self.callback = callback

    def get_all_snapshots(self):
        return {self.quote.symbol: self.quote}

    def start(self):
        self.started = True


def _quote(price: float) -> Quote:
    return Quote(
        symbol="510300",
        timestamp=datetime(2024, 1, 2, 10, 0),
        last_price=price,
        open=price,
        high=price,
        low=price,
        pre_close=price,
        volume=100,
        amount=price * 100,
    )


def _controller(tmp_path, **kwargs):
    notifier = DummyNotifier()
    kill_switch = KillSwitch(path=tmp_path / "kill_switch.json", notification_manager=notifier)
    return RealTimeRiskController(notification_manager=notifier, kill_switch=kill_switch, **kwargs), notifier, kill_switch


def test_realtime_risk_updates_portfolio_value(tmp_path) -> None:
    controller, _, _ = _controller(tmp_path)
    portfolio = PaperPortfolio(cash=100, positions={"510300": 100})

    state = controller.update_market_data({"510300": _quote(4.0)}, portfolio)

    assert controller.current_value == 500
    assert state.kill_switch_active is False


def test_realtime_risk_daily_loss_triggers_kill_switch(tmp_path) -> None:
    controller, notifier, kill_switch = _controller(tmp_path, daily_loss_limit=0.03)
    portfolio = PaperPortfolio(cash=0, positions={"510300": 100})
    controller.intraday_start_value = 500

    controller.update_market_data({"510300": _quote(4.7)}, portfolio)

    assert kill_switch.is_active()
    assert any(item[0] == "CRITICAL" for item in notifier.sent)


def test_realtime_risk_drawdown_triggers(tmp_path) -> None:
    controller, _, kill_switch = _controller(tmp_path, drawdown_limit=0.10)
    portfolio = PaperPortfolio(cash=0, positions={"510300": 100})
    controller.equity_values = [500, 600]
    controller.intraday_start_value = 500

    controller.update_market_data({"510300": _quote(5.0)}, portfolio)

    assert kill_switch.is_active()


def test_realtime_risk_start_monitoring_registers_callback(tmp_path) -> None:
    controller, _, _ = _controller(tmp_path)
    provider = DummyProvider(_quote(4.0))
    portfolio = PaperPortfolio(cash=0, positions={"510300": 100})

    controller.start_monitoring(provider, portfolio, check_interval_seconds=1)
    provider.callback(provider.quote)

    assert provider.started
    assert controller.current_value == 400


def test_realtime_risk_empty_quotes_safe(tmp_path) -> None:
    controller, _, _ = _controller(tmp_path)

    state = controller.update_market_data({})

    assert state.events == []
    assert controller.current_value is None
