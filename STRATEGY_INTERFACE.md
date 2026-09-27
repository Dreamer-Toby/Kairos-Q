# 日频策略接口

策略契约定义在 `src/strategies/base.py`。本分支只启用 `daily` 数据频率。

每个策略继承 `StrategyBase`，提供 `spec: StrategySpec`，实现：

```python
def generate_target_weights(self, market_data, current_date, symbols, params, state):
    # 返回 StrategyDecision；无需调仓时返回 None。
    ...
```

- `market_data`：标的到 DataFrame 的映射，日期索引升序且不重复。必须包含 `open, high, low, close, volume`；可包含 `amount, amplitude, pct_change, change, turnover_rate, prev_close` 和交易状态字段。
- `current_date`：当前决策交易日。策略读取数据时应截断到该日，不得访问未来数据。
- `symbols`：本次标的池；`params`：策略参数；`state`：引擎传入的策略状态。
- `StrategyDecision` 包含决策日期、目标权重、`Signal` 列表和原因。没有调仓决策时返回 `None`。
- 撮合语义：当前日收盘后生成信号，下一根日线开盘成交，交易限制和成本由市场/引擎层执行。

策略不得自行联网，或导入 Streamlit、AKShare、Backtrader。行情由数据层统一缓存；界面、因子研究和回测使用同一个 provider。

新增策略通过 `src/strategies/registry.py` 的注册机制接入；参考 `buy_and_hold.py` 和 `monthly_momentum.py`。先用固定行情验证信号、调仓时间及未来数据隔离，再运行完整测试。
