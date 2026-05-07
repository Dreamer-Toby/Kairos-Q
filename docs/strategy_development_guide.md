# Strategy Development Guide

本指南说明如何在本项目中新增一个策略插件。策略只负责生成目标权重，不负责数据下载、交易约束、风险约束、下单或页面展示。

## 快速创建

```powershell
python -m src.strategies.create my_new_strategy
```

命令会生成：

- `src/strategies/my_new_strategy.py`
- `tests/test_my_new_strategy.py`
- 在 `src/strategies/registry.py` 的 `default_registry()` 中注册策略

生成后的文件包含 `TODO` 注释。开发者只需要补充策略说明、参数 schema 和 `generate_target_weights()` 核心逻辑。

## 开发流程

1. 运行生成器创建骨架。
2. 在策略文件中填写 `StrategySpec`。
3. 实现 `generate_target_weights()`。
4. 用 deterministic mock 数据补充测试。
5. 运行：

```powershell
python -m compileall .
pytest --tb=short -q
python -c "import app"
```

## StrategyBase 接口

策略类必须继承 `StrategyBase`，并实现：

```python
def generate_target_weights(
    self,
    market_data,
    current_date,
    symbols,
    params,
    state,
):
    ...
```

输入契约：

- `market_data`：`dict[str, pd.DataFrame]`，每个 DataFrame 是标准 OHLCV。
- `current_date`：当前信号日期。
- `symbols`：本次回测传入的标的池。
- `params`：页面或配置传入的参数。
- `state`：策略可用的轻量状态字典。

输出契约：

- 返回 `StrategyDecision` 表示本日调仓目标。
- 返回 `None` 表示本日不调仓。
- `target_weights` 是目标权重，不是订单。
- 权重总和应小于等于 1，剩余部分视为现金。

## StrategySpec 字段

- `strategy_id`：唯一 snake_case id。
- `name`：页面显示名称。
- `description`：策略说明。
- `default_params`：默认参数。
- `param_schema`：页面参数渲染规则。
- `required_data_fields`：需要的行情字段。
- `supported_frequencies`：支持频率，当前通常是 `daily`。
- `asset_types`：支持资产类型，例如 `etf`、`stock`。

## param_schema 规则

常用类型：

- `int` / `float`：数字输入。
- `bool`：checkbox。
- `select`：下拉选择，需要 `options`。
- `text`：文本输入。

建议字段：

- `label`：页面显示名。
- `default`：默认值。
- `min` / `max` / `step`：数值约束。
- `options`：select 的选项。

## 常见错误

- 不要 import `streamlit`、`akshare`、`backtrader`。
- 不要在策略里读取 CSV 或调用数据源。
- 不要读取 `current_date` 之后的数据。
- 不要在策略中写停牌、涨跌停、成交量、佣金、滑点或现金不足逻辑。
- 不要在策略中写组合最大仓位、禁买禁卖或回撤降仓逻辑。
- 不要依赖固定 ETF 池，使用传入的 `symbols`。

## 示例策略

```python
class ExampleEqualWeightStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="example_equal_weight",
        name="Example Equal Weight",
        description="每次调仓等权持有传入标的池。",
        default_params={"rebalance_frequency": "monthly"},
        param_schema={
            "rebalance_frequency": {
                "type": "select",
                "label": "调仓频率",
                "options": ["monthly"],
                "default": "monthly",
            }
        },
        required_data_fields=["open", "high", "low", "close", "volume"],
        supported_frequencies=["daily"],
        asset_types=["etf"],
    )

    def generate_target_weights(self, market_data, current_date, symbols, params, state):
        available = [symbol for symbol in symbols if symbol in market_data]
        if not available:
            return None
        weight = 1.0 / len(available)
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights={symbol: weight for symbol in available},
            signals=[
                Signal(symbol=symbol, score=None, selected=True, target_weight=weight)
                for symbol in available
            ],
            reason="equal_weight",
        )
```
