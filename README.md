# ETF 动量轮动回测 Web 系统

本项目是一个本地可运行的量化回测 Web MVP。当前实现 AKShare ETF 日线数据、Backtrader 回测、Streamlit 页面、QuantStats 绩效分析和 Plotly 图表。工程重点是把页面、数据源、策略、回测引擎和绩效分析拆开，先保证能稳定运行，再为后续扩展留出清晰边界。

## 安装

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -r requirements.txt
```

## 运行

```powershell
streamlit run app.py
```

Streamlit 使用 multipage 结构：

- `app.py`：入口和回测页壳，保持轻量；
- `pages/01_backtest.py`：回测；
- `pages/02_run_history.py`：Run History；
- `pages/03_batch_experiments.py`：Batch；
- `pages/04_factor_analysis.py`：因子分析；
- `pages/05_strategy_sandbox.py`：策略沙箱；
- `pages/06_paper_trading.py`：模拟交易；
- `pages/07_data_management.py`：数据管理；
- `pages/08_system.py`：系统管理。

共用 Streamlit 组件放在 `src/visualization/components.py`，Plotly 图表放在 `src/visualization/charts.py`。

默认 ETF 池：

- `510300` 沪深300ETF
- `510500` 中证500ETF
- `159915` 创业板ETF
- `513100` 纳指ETF
- `518880` 黄金ETF
- `511010` 国债ETF

默认策略为 `MonthlyMomentumRotationStrategy`，参数为 `lookback=60`、`top_n=2`、月度调仓、等权持有。页面也可以从注册表选择买入持有、等权再平衡、均线趋势和波动率调整动量等研究策略。

## 项目结构

```text
.
├── app.py
├── requirements.txt
├── README.md
├── AGENTS.md
├── src
│   ├── config.py
│   ├── data          # DataProvider、AKShare 实现、清洗和 provider factory
│   ├── strategies    # StrategyBase、StrategyRegistry、策略插件
│   ├── factors       # FactorBase、FactorRegistry、基础因子
│   ├── engines       # BacktestEngine、Backtrader 实现和 engine factory
│   ├── risk          # 组合风险约束和 RiskOverlay
│   ├── optimization  # 组合优化器和协方差估计
│   ├── oms           # 订单管理、合规预检、实时风控和 Kill Switch
│   ├── broker        # Broker Adapter、模拟券商、对账和执行算法
│   ├── analysis      # 绩效指标、run history、报告和实验对比
│   ├── experiments   # Batch Runner
│   ├── visualization # Plotly 图表
│   └── utils
├── data
│   ├── cache
│   ├── raw
│   └── processed
├── results
│   ├── reports
│   └── figures
│   ├── runs
│   └── batches
├── configs
│   └── presets
└── tests
```

## 架构边界

- `app.py` 只负责页面交互和展示，不写策略、数据下载或 Backtrader 下单细节。
- `src/data` 通过 `DataProvider` 返回标准 OHLCV。
- `src/strategies` 通过 `StrategyBase` 和 `StrategyRegistry` 管理策略插件。
- `src/risk` 在策略输出后修正组合目标权重。
- `src/engines` 通过 `BacktestEngine` 封装回测执行。
- `src/analysis` 封装绩效指标和可选 QuantStats HTML 报告。

## 数据源

当前支持两个数据源：

- `akshare` / `akshare_etf`：通过 AKShare 获取 ETF、A 股股票和常见指数日线行情，页面选择“AKShare”。
- `csv`：从本地 CSV 文件读取行情，页面选择“CSV”。

### AKShare 数据源

AKShare 数据源默认使用前复权日线数据，代码使用不带交易所后缀格式，例如 `510300`、`600000`、`000300`。系统会把 AKShare 中文字段清洗成标准 OHLCV，并缓存到本地 DuckDB。

数据源会通过 `src/data/symbol_utils.py` 自动识别标的类型并路由：

- ETF：如 `510300`、`159915`，调用 ETF 日线接口；
- A 股股票：如 `600000`、`000001`、`300750`，调用 A 股股票日线接口；
- 指数：如 `000300` 沪深300、`000905` 中证500、`000001` 上证综指，调用指数日线接口。

如果 AKShare 接口临时失败，provider 会按现有重试机制处理；某个标的数据获取失败会以清晰错误返回，不会改变数据契约。

### 基本面数据

`src/data/fundamental.py` 提供基本面数据 MVP，当前通过 AKShare 获取 A 股估值指标，并写入 DuckDB：

- `pe_ttm`：TTM 市盈率；
- `pb`：市净率；
- `market_cap`：总市值；
- `circulating_cap`：流通市值。

基本面数据会记录 `fetched_at` 和 `available_at`，因子计算时只读取计算截止日期之前可获得的数据。基本面接口失败时会返回空数据并记录 warning，不阻断回测。

### 另类数据接口预留

`src/data/alt_data.py` 定义了 `AltDataProvider` 抽象接口：

```python
get_data(symbols, start_date, end_date) -> pd.DataFrame
```

本阶段不接入具体另类数据源，只预留未来扩展资金流向、融资融券、龙虎榜、新闻情绪等数据的标准入口。

## 数据缓存

AKShare / CSV 行情读取后会缓存到 `data/market.duckdb`。

- AKShare 调用失败时自动重试，默认最多 3 次，指数退避（1s/2s/4s）。
- 缓存版本基于 `updated_at` 判断是否过期，默认 TTL 为 24 小时。
- “数据管理 / Data Manager”页面可以查看、清理和导出缓存索引。
- 旧版 `data/cache/*.csv` 文件会在首次创建 DuckDB 时自动导入，但不会被删除；数据库损坏或缺失时仍可作为 fallback。
- `CacheManager` 模块位于 `src/data/cache_manager.py`。

### CSV 数据源

默认目录：

```text
data/csv/
```

文件名规则：

```text
data/csv/510300.csv
data/csv/510500.csv
```

支持标准英文字段：

```csv
date,open,high,low,close,volume,amount
2024-01-02,10,11,9,10.5,1000,10000
```

也支持 AKShare 中文字段：

```csv
日期,开盘,最高,最低,收盘,成交量,成交额
2024-01-02,10,11,9,10.5,1000,10000
```

`amount` / `成交额` 可选。读取后会统一转换为标准 OHLCV。

## CSV 数据导入

“数据管理 / Data Manager”页面支持上传 CSV 文件并导入到 `data/csv/` 目录。

- 导入前会验证 CSV 是否符合 OHLCV 数据契约。
- 支持英文和中文字段名。
- 导入时自动标准化字段名。
- 导入辅助模块位于 `src/data/data_import.py`。

## 标的池管理

系统支持两种标的池模式：

- 手动输入：直接使用页面左侧输入的 ETF 列表。
- UniverseProvider：基于 `src/data/universe.py` 中的标的池记录做日期、退市、停牌和成交量过滤。

标的池 registry 默认保存到 `configs/universe/universe_registry.json`。

- 回测时如果启用 UniverseProvider，策略仍只输出 `target_weights`，由引擎在可交易池内过滤。
- 退市标的会在退市日附近触发强制平仓记录。
- 标的池管理页面可以查看、编辑和删除 registry 记录。

## 公司行为

公司行为日志位于 `src/data/corporate_actions.py`，并写入 `data/market.duckdb`。

- 当前阶段只记录分红、拆股、合并、更名等已知公司行为。
- 系统不会自动做额外复权处理，仍以数据源前复权结果为准。
- 回测和 Run Report 只会把公司行为作为提示信息写入 warning。
- 数据管理页面可以查看和新增公司行为记录。

## 数据库

本项目使用两个本地嵌入式数据库，不需要外部服务：

- DuckDB 行情库：`data/market.duckdb`，由 `src/data/db.py` 封装。
- SQLite Run/Batch 元数据库：`results/runs.sqlite`，由 `src/analysis/db.py` 封装。

DuckDB 中的核心表：

- `ohlcv`：保存日线行情，字段包括 `date`、`symbol`、`open`、`high`、`low`、`close`、`volume`、`amount`、`provider`、`adjust`、`updated_at`。
- `data_versions`：保存数据版本，字段包括 `symbol`、`provider`、`adjust`、`start_date`、`end_date`、`row_count`、`fetched_at`、`checksum`。
- `factor_values`：保存因子计算缓存，字段包括 `date`、`symbol`、`factor_id`、`value`、`params_hash`、`updated_at`。
- `fundamentals`：保存基本面指标，字段包括 `symbol`、`date`、`pe_ttm`、`pb`、`market_cap`、`circulating_cap`、`provider`、`fetched_at`、`available_at`。

SQLite 中的核心表：

- `runs`：保存 Run Index 需要的指标、metadata、run_score、batch_id 和状态字段。
- `batches`：保存 batch 标题、状态、成功/失败数量、best_run_id 和 tags。

兼容机制：

- 文件 artifacts 仍然保留：`results/runs/{run_id}/` 和 `results/batches/{batch_id}/` 不会被删除。
- 如果 SQLite 缺少某个 run/batch，但文件系统中存在，会自动补录到 `runs.sqlite`。
- 如果 SQLite 损坏或不可用，Run History / Batch Index 会 fallback 到文件扫描。
- 如果 DuckDB 损坏或缺失，行情缓存管理会 fallback 到旧 `data/cache/` 文件；正常情况下 CacheManager 操作 DuckDB 版本记录。

### 数据契约

所有 `DataProvider` 输出的日线 DataFrame 必须满足：

- index 是 `pandas.DatetimeIndex`；
- index 按日期升序；
- index 不重复；
- 至少包含 `open`、`high`、`low`、`close`、`volume`；
- 可以包含 `amount`；
- 可以包含 `limit_up`、`limit_down`、`is_suspended`、`is_tradable`；
- `open/high/low/close/volume` 必须是数值；
- `close` 不能为空；
- 空数据、字段缺失、日期解析失败要抛出清晰异常。

统一校验在 `src/data/cleaning.py` 中，新增 provider 应复用 `normalize_ohlcv_frame()` 或 `validate_ohlcv_frame()`。

CSV 可选扩展字段：

```csv
date,open,high,low,close,volume,amount,limit_up,limit_down,is_suspended,is_tradable
```

中文 CSV 也支持 `涨停价`、`跌停价`、`是否停牌`、`是否可交易`。

## 策略机制

1. 每个策略继承 `StrategyBase`。
2. 每个策略声明 `StrategySpec`，包含 `strategy_id`、`name`、`description`、`default_params`、`param_schema`、`required_data_fields`、`supported_frequencies`、`asset_types`。
3. 策略只接收标准化行情数据、当前日期、标的列表、参数和状态。
4. 策略输出 `StrategyDecision`，其中包含结构化 `target_weights`、`signals` 和 `reason`。
5. 在 `StrategyRegistry` 注册后，Streamlit 页面会从注册表读取并展示策略。
6. 回测引擎只消费策略输出的目标权重，不写死具体策略。

当前已实现：

- `MonthlyMomentumRotationStrategy`：每月第一个实际交易日按过去 `lookback` 个交易日收益率排名，选择前 `top_n` 个 ETF 等权持有。
- `BuyAndHoldStrategy`：首个可交易日等权买入全部传入标的，之后持有不动。
- `EqualWeightRebalanceStrategy`：按 `rebalance_frequency` 将标的池等权持有，支持 `target_symbols` 限定标的，可作为 sanity check。
- `MovingAverageTrendStrategy`：对每个标的计算短、长均线，`short_ma > long_ma` 时入选，多个入选标的等权，否则空仓。
- `VolatilityAdjustedMomentumStrategy`：用过去动量除以收益率波动率排序，选择 `top_n`，支持等权或逆波动率权重。
- `MultiFactorStrategy`：从 `FactorRegistry` 读取多个因子，标准化合成 alpha，并通过组合优化器生成目标权重。

## 如何新增一个策略

可以用策略骨架生成器创建新策略：

```powershell
python -m src.strategies.create my_new_strategy
```

生成器会创建策略文件、测试模板，并更新 `default_registry()` 注册代码。完整说明见：

```text
docs/strategy_development_guide.md
```

手动新增策略时仍需：

1. 在 `src/strategies/` 下新增策略文件。
2. 继承 `StrategyBase`。
3. 定义完整 `spec`。
4. 实现 `generate_target_weights(...)`。
5. 在 `src/strategies/registry.py` 的 `default_registry()` 中注册策略。
6. 添加最小测试，至少验证注册、mock 数据输出和必要时的 engine 路径。

新增策略必须有 deterministic mock 数据测试；策略不能读取固定 ETF 池、不能调用数据源，也不能写市场约束或风险约束逻辑。

策略中禁止导入：

- `streamlit`
- `akshare`
- `backtrader`

## 因子框架

因子层位于 `src/factors/`，与策略层平行但独立。因子负责计算信号值，策略仍然负责输出 `target_weights`；本阶段不会把因子直接接入交易决策，也不会改变现有策略行为。

核心接口：

```python
compute(prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series
```

- 输入是多标的标准 OHLCV 行情和计算截止日期；
- 输出是以 symbol 为 index 的因子值；
- 因子只能使用截止日期及之前的数据，防止前视偏差；
- 因子必须声明 `FactorSpec`，包括 `factor_id`、名称、描述、分类、默认参数和 `param_schema`；
- 因子通过 `FactorRegistry` 注册，页面会从注册表发现可用因子。

当前内置基础因子：

- `MomentumFactor`：N 日收益率，默认 `window=20`；
- `VolatilityFactor`：N 日收益率标准差，默认 `window=20`；
- `TurnoverFactor`：N 日平均换手率；缺少流通股本时使用成交量相对变化；
- `MeanReversionFactor`：收盘价相对 N 日均线偏离度，默认 `window=20`。
- `PEFactor`：TTM 市盈率；
- `PBFactor`：市净率；
- `MarketCapFactor`：总市值。

因子分析工具位于 `src/analysis/factor_analysis.py`：

- IC / IR：支持 Rank IC（Spearman）和 Normal IC（Pearson）；
- 分层回测：按因子值分组，统计各组平均前瞻收益和 top-bottom 多空收益；
- 因子衰减：统计不同前瞻持有期的 IC；
- 因子相关性：检查多个因子是否提供独立信息；
- 因子面板计算：可选将结果缓存到 DuckDB 的 `factor_values` 表，相同参数通过 `params_hash` 复用。

页面新增 “Factor Analysis / 因子分析” 页签，可以选择因子、标的池、时间范围、前瞻收益窗口和 IC 方法，并展示 IC 序列、IC 汇总、分层收益、因子衰减和多因子相关性。当前因子分析只是研究工具，不是多因子策略、机器学习模型或自动优化器。

## 组合优化

组合优化层位于 `src/optimization/`，输入预期收益、协方差矩阵和可选约束，输出一组目标权重。优化器不读取行情源、不下单、不绕过风险层；输出仍会作为策略 `target_weights` 进入现有 `PortfolioConstraintEngine`、市场约束和 Backtrader adapter。

当前支持：

- `EqualWeightOptimizer`：等权组合；
- `MinVarianceOptimizer`：最小方差组合；
- `RiskParityOptimizer`：风险平价组合；
- `MaxSharpeOptimizer`：最大 Sharpe 组合。

约束 MVP 包括：

- 最小 / 最大个股权重；
- long-only 权重非负约束；
- 可选换手约束接口。

协方差估计位于 `src/optimization/covariance.py`：

- `sample_covariance(returns)`：样本协方差；
- `ledoit_wolf_shrinkage(returns)`：轻量 Ledoit-Wolf 风格收缩估计；
- `returns_from_prices(market_data, lookback, current_date)`：从标准行情构造日收益矩阵。

优化器使用 `scipy.optimize.minimize`，不会引入 `cvxpy`、机器学习库或自动寻优器。

## 多因子策略与策略沙箱

`MultiFactorStrategy` 位于 `src/strategies/multi_factor.py`，并通过 `StrategyRegistry` 注册。它把 Phase 20 的因子框架接到策略层，但不修改 `StrategyBase` 接口。

流程：

1. 从 `FactorRegistry` 读取用户配置的因子；
2. 在当前调仓日计算每个因子的截面值；
3. 用 z-score 或 rank 做标准化；
4. 按用户给定因子权重合成 alpha；
5. 用组合优化器将 alpha 和协方差矩阵转换为目标权重；
6. 目标权重继续进入现有风险层和执行层。

主要参数：

- `factor_ids`：逗号分隔的因子 ID；
- `factor_weights`：因子权重 JSON；
- `factor_params`：各因子参数 JSON；
- `optimizer`：`equal_weight`、`min_variance`、`risk_parity` 或 `max_sharpe`；
- `normalization_method`：`zscore` 或 `rank`；
- `covariance_method`：`sample` 或 `ledoit_wolf`；
- `rebalance_frequency`：`monthly` 或 `daily`。

页面新增 “Strategy Sandbox / 策略沙箱” 页签，可直接选择因子、因子权重、优化方法、标的池和时间范围并运行回测。沙箱底层复用 `MultiFactorStrategy` 和现有回测引擎，不是独立撮合系统。

Batch 历史结果中新增参数敏感性热力图入口，逻辑位于 `src/analysis/sensitivity.py`，用于从 batch result 中按两个参数维度聚合 `run_score`、Sharpe、Sortino、总收益或最大回撤等指标。

## 如何替换数据源

1. 在 `src/data/` 下新增 provider。
2. 继承 `DataProvider`。
3. 实现 `get_history(...)`。
4. 返回符合数据契约的标准 OHLCV。
5. 复用 `normalize_ohlcv_frame()` 或 `validate_ohlcv_frame()`。
6. 在 `src/data/factory.py` 中注册 provider id。
7. 添加 provider 测试和 engine 路径测试。

策略和回测引擎不需要感知数据来源。当前 MVP 已实现 `akshare_etf` 和 `csv`。

## 如何替换回测引擎

1. 在 `src/engines/` 下新增 engine。
2. 继承 `BacktestEngine`。
3. 输入标准行情、策略实例和 `BacktestConfig`。
4. 输出 `BacktestResult`。
5. 新引擎负责把策略输出的 `target_weights` 转成自身的执行指令。
6. 在 `src/engines/factory.py` 中注册 engine id。

当前 MVP 只实现 `backtrader`。

## 回测撮合规则

当前 MVP 固定采用以下日频撮合假设：

- 每个 bar 代表一个完整交易日。
- 策略在 `signal_date` 收盘后生成目标权重。
- 不启用 cheat-on-close。
- 不启用 cheat-on-open。
- Backtrader 默认 market order 在下一根 bar 开盘成交。
- 因此 `signal_date` / `order_date` 和 `executed_date` 通常不是同一天。

字段语义：

- `signal_date`：策略使用截至该日收盘可见的数据生成信号。
- `order_date`：adapter 在 Backtrader 当前 bar 提交订单的日期，当前等于 `signal_date`。
- `executed_date`：Backtrader 实际成交日期，默认应为下一根可交易 bar。

月度动量策略只使用 `market_data.index <= signal_date` 的历史 close 计算动量，不读取信号日之后的数据。修改策略或 engine 时，必须同步更新测试和本文档，不能隐藏成交时点假设。

## 组合风险约束 MVP

策略输出的是 `raw_target_weights`，组合风险约束层会在下单前生成 `constrained_target_weights`。执行层只使用修正后的目标权重下单，剩余未配置到标的的权重视为现金。

当前执行顺序：

```text
策略 raw_target_weights
  -> PortfolioConstraintEngine
  -> constrained_target_weights
  -> 两阶段调仓执行
  -> 市场交易约束
```

三层职责保持分离：

- 风险层回答“目标仓位是否合理”，例如单标过大、现金过低、禁买禁卖或换手过高。
- 市场约束层回答“这笔订单当天能不能成交”，例如停牌、涨停、跌停、成交量和 lot_size。
- 资金执行层回答“现在有没有真实现金执行”，例如卖出失败、部分成交、现金缓冲和手续费滑点缩量。

当前支持的组合约束：

- 单标最大权重：`max_position_weight`，默认 `0.5`，超出部分截断为现金。
- 最小现金比例：`min_cash_weight`，默认 `0.02`，总目标仓位超过上限时按比例缩放。
- 禁买列表：`buy_blacklist`，如果目标权重大于当前权重，则最多保持当前仓位。
- 禁卖列表：`sell_blacklist`，如果目标权重小于当前权重，则至少保持当前仓位。
- 最大单次换手：`max_turnover_per_rebalance`，启用后按线性比例缩小本次调仓幅度。
- 简单回撤风控：默认关闭；启用后当当前组合回撤超过阈值，将风险资产总目标权重缩到 `drawdown_risk_target_weight`。

结果记录中会保留：

- `raw_target_weights`：策略原始目标权重。
- `constrained_target_weights`：风险约束后的目标权重。
- `risk_adjustments`：逐条记录被哪条规则改了什么。
- `risk_rules_applied`：本次触发的规则名。

新增组合约束时，应优先扩展 `src/risk/portfolio_constraints.py`，保持输入输出为纯权重和上下文，不要读取行情源、不下单、不写 Streamlit 逻辑，并补 deterministic 测试。

## 真实交易约束 MVP

页面可选择启用“真实交易约束”。约束不写进策略，也不写进 `app.py` 业务逻辑，而是通过 `MarketRule` 和 `TradeConstraintChecker` 进入 Backtrader adapter。

当前支持：

- 停牌 / 不可交易：`is_suspended=true`、`is_tradable=false` 或 `volume=0` 时订单拒绝，`reject_reason=suspended_or_not_tradable`。
- 涨停买不进：买入订单在执行日 `open >= limit_up` 时拒绝，`reject_reason=limit_up_buy_blocked`。
- 跌停卖不出：卖出订单在执行日 `open <= limit_down` 时拒绝，`reject_reason=limit_down_sell_blocked`。
- 滑点：`FixedBpsSlippageModel`，买入价为 `open * (1 + bps / 10000)`，卖出价为 `open * (1 - bps / 10000)`。启用涨跌停检查时价格不会越过边界，并记录 `price_capped`。
- 成交量约束：`max_fill_shares = volume * max_volume_participation`，可选择允许部分成交。部分成交会向下取整到 `lot_size`。
- 最小交易单位：默认 ETF / 股票 `lot_size=100`，低于一手拒绝，`reject_reason=below_lot_size`。
- 现金不足：买入时会按 `lot_size` 缩小成交数量；仍不足则拒绝，`reject_reason=insufficient_cash`。
- 费用模型：`FeeSchedule` 支持佣金率、最低佣金、ETF 免最低佣金、卖出单边印花税和沪市过户费。订单记录会保留 `commission`、`stamp_tax`、`transfer_fee`、`total_fee` 以及预估费用字段。
- 滑点模型：默认 `FixedBpsSlippageModel`，可选 `SqrtImpactSlippageModel`，用近期波动率和成交量参与率估算极简市场冲击 bps。

### 交易成本

费用计算统一位于 `src/market/fees.py`：

- 佣金：按交易金额比例计算，可设置最低佣金，默认最低佣金为 5 元。
- ETF：可配置免最低佣金，默认 ETF 不征收印花税。
- 印花税：卖出单边征收，默认 0.05%。
- 过户费：沪市前缀标的默认 0.001%，深市免。
- `FeeSchedule` 支持按资产类型和标的前缀覆盖费率。

市场冲击位于 `src/market/slippage.py`：

- `FixedBpsSlippageModel`：固定 bps 滑点。
- `SqrtImpactSlippageModel`：`impact_bps = coefficient * volatility * sqrt(order_size / volume) * 10000`，并支持上限和兜底 bps。

当前 MVP 保持 Backtrader 原有撮合和 broker 佣金机制不变，增强费用主要用于约束层预估、订单记录、Run Report 和 `performance_summary` 汇总。

## 调仓执行一致性

启用真实交易约束时，调仓采用两阶段执行：

1. `sell_phase`：`signal_date` 收盘后先提交需要降低仓位或清仓的卖单。
2. `buy_phase`：卖单在下一根 bar 由 Backtrader 确认后，下一次 `next()` 再根据真实 broker cash 提交买单。

这意味着买单通常会比卖单晚一个交易日成交。选择这个 MVP 方案是为了保证可解释和可测试：买入只使用真实现金，不使用“假设卖出成功”的预期现金。

资金规则：

- 买入资金只能使用当前真实现金和已成功卖出释放的真实现金。
- 卖出失败不会释放现金，后续买入会缩小或拒绝。
- 卖出部分成交只释放实际成交现金。
- 默认 `cash_buffer_pct=0.01`，买入最多使用 `cash * (1 - cash_buffer_pct)`。
- 买入估算会考虑滑点后价格、手续费和 `lot_size`。
- 资金不足时按 `lot_size` 向下缩小；仍不足则拒绝。
- 回测不允许明显负现金，测试容忍极小浮点误差。

结果中新增：

- `rebalance_plans`：记录 `sell_phase` / `buy_phase`、计划卖单/买单、cash buffer、可用买入现金。
- `cash_records`：记录每个 bar 的 cash、portfolio value、reserved cash 和 available cash。

订单记录会包含约束追踪字段：

- `constraint_status`
- `reject_reason`
- `price_capped`
- `slippage_bps`
- `expected_price`
- `expected_size`
- `expected_value`
- `max_fill_shares`

MVP 限制：

- 当前仍是日频近似模型，不是完整交易所撮合系统。
- 缺失 bar 仍按当前数据源逻辑处理；如果执行日没有 bar，会记录 `missing_execution_bar`。
- 未处理分钟线、盘口、排队、涨跌停打开、成交量分时分布、零股卖出特例。
- 滑点通过 Backtrader broker slippage 影响实际成交，同时记录约束层预估价格。
- 两阶段调仓会让买入通常晚于卖出一个交易日，不是完整的交易所组合撮合模型。

## 调仓复盘 / Rebalance Audit

`src/analysis/rebalance_audit.py` 提供 `RebalanceAuditBuilder`，用于把一次调仓中已经发生的策略、风险、计划、订单、资金和持仓记录汇总成一张可读表。audit 层只解释结果，不参与交易决策，也不会改变回测输出。

页面运行回测后，在“调仓复盘”页签可以查看 audit 表、选择某一次调仓查看详情，并在“下载”页签下载 `rebalance_audit.csv`。

audit 表重点字段：

- `raw_target_weights`：策略原始目标权重，即策略本来想买什么。
- `constrained_target_weights`：组合风险约束后的目标权重，即执行层实际参考的目标。
- `risk_adjustments` / `risk_rules_applied`：风险层做了哪些修正。
- `planned_sells` / `planned_buys`：执行层计划卖什么、买什么。
- `rejected_orders` / `rejected_reasons`：市场或资金约束导致的拒单原因。
- `partially_filled_orders`：成交量等约束导致的部分成交。
- `cash_before`、`cash_after_sell_phase`、`cash_after_buy_phase`、`available_cash_for_buys`、`cash_buffer`：调仓过程中的资金状态。
- `executed_buys` / `executed_sells`：最终实际成交的买卖单。
- `post_rebalance_snapshot_date`：该次调仓对应的实际持仓快照日期。
- `final_weights_at_snapshot`：该快照日期的实际持仓权重。
- `target_weight_gap`：目标权重和最终持仓权重的差异。
- `main_reason_for_gap`：对差异的简单主因判断。
- `human_readable_summary`：基于真实记录生成的人类可读总结。

gap 主因判断是 MVP 规则：

1. 有拒单时优先使用 `reject_reason`。
2. 有部分成交时标记为 `partial_fill`。
3. 有风险调整且目标和最终持仓差异明显时标记为 `risk_constraint`。
4. 有现金不足或买入缩小时标记为 `insufficient_cash`。
5. 小的残差通常视为 `lot_size_or_cash_residual`。

当前 audit 限制：

- 只做调仓级别汇总，不做行业归因、因子归因或收益归因模型。
- `human_readable_summary` 是规则化摘要，不是自然语言推理系统。
- audit 使用 `position_history` 中该次调仓结束后的实际持仓快照，不再用回测最终持仓冒充中间结果。

## 持仓历史

回测引擎会记录 `position_history`，每个交易日保存实际 broker 状态：

- `date`
- `symbol`
- `size`
- `close`
- `market_value`
- `weight`
- `cash`
- `portfolio_value`

这张表来自实际 broker 状态，不是目标权重推导出来的伪持仓。它用于：

- 精确解释每次调仓后的实际仓位；
- 让 audit 使用正确快照；
- 后续 benchmark、归因和导出。

## Benchmark 对比

当前支持两类 benchmark：

- `buy_and_hold_symbol`：单标的买入并持有；
- `equal_weight_universe`：对当前标的池做等权买入并持有。

benchmark 只在分析层使用，不影响策略和执行。对比结果包含：

- benchmark 净值曲线；
- benchmark 总收益、年化收益、最大回撤；
- 策略超额收益；
- 策略与 benchmark 最终比值。

## 绩效分析与交易统计

`src/analysis/performance.py` 会基于净值曲线计算回测绩效指标，`src/analysis/trade_stats.py` 会基于 `orders` 和 `trades` 计算交易统计。两者只做分析和报告，不影响策略、风控、撮合或执行。

绩效指标包含：

- 总收益、期末资金、年化收益、年化波动率、最大回撤、Sharpe、Calmar；
- Sortino Ratio：用下行波动衡量风险调整收益；
- Omega Ratio：默认阈值为 0 的收益/损失比；
- 最大回撤持续天数：从最大回撤前高到恢复前高，未恢复则到净值序列末尾；
- 月度胜率：月度收益为正的月份比例；
- 最长连续亏损月数；
- 最终净值 `final_equity`，与 `final_value` 保持一致。

交易统计包含：

- 总交易笔数、买入笔数、卖出笔数；
- 平仓交易数、成功交易数、失败交易数和交易胜率；
- 平均盈利、平均亏损、盈亏比、最大单笔盈利、最大单笔亏损；
- 平均持仓天数（当 `trades` 包含 `open_date` 和 `close_date` 时）；
- 总手续费 / 佣金；
- Profit Factor。

这些字段会写入 `performance_summary.json`，并可在 Run Report、Run Comparison 和 Batch Experiments 中展示或排序。`run_score` 公式保持不变。

## 回测可信度

`src/analysis/walk_forward.py`、`src/analysis/sample_split.py`、`src/analysis/monte_carlo.py`、`src/analysis/multiple_testing.py` 和 `src/analysis/overfitting.py` 提供一组只读分析工具，用来判断回测和批量实验是否更接近样本外可信结果。它们只分析已有结果，不改变策略、撮合、风控或执行。

包含的能力：

- Walk-Forward：用滚动训练窗口 + 样本外窗口做顺序验证，复用现有 BatchRunner；
- 样本内/外分离：按日期比例或 cutoff 切分 train / test；
- Monte Carlo：基于日收益做 bootstrap 抽样，固定随机种子时可复现；
- 多重检验校正：Bonferroni、FDR 和 Deflated Sharpe Ratio；
- 过拟合检测：结合样本内/外衰减、参数空间差距和 Deflated Sharpe 给出风险等级。

`Batch Report` 会加入统计可信度章节，`Run Report` 在存在 Monte Carlo artifact 时会显示对应章节。多重检验和过拟合结果只用于提示和分析，不会自动剔除参数或改变 run。

## 高级分析

`src/analysis` 中新增一组只读高级分析工具，用来解释回测结果，不改变策略、风控、撮合或执行。

### 收益归因

`src/analysis/attribution.py` 提供简化 Brinson 归因：

- 输入：组合权重历史、benchmark 权重和资产收益；
- 输出：总超额收益、配置效应、选择效应和交互效应；
- Run Report 会在存在足够持仓和收益数据时展示归因摘要。

当前归因是 MVP，主要用于 ETF / 股票组合层面的权重偏离和资产选择解释，不做行业层级归因树或复杂收益归因模型。

### 统计检验

`src/analysis/statistical_tests.py` 提供：

- `strategy_significance_test()`：单样本 t-test，或有 benchmark 时的配对 t-test；
- `bootstrap_significance()`：bootstrap p-value 和置信区间。

统计检验只用于提示策略收益是否显著，不改变 `run_score`、Run Comparison 排序或 batch 参数选择。

### 容量分析

`src/analysis/capacity.py` 提供轻量容量估算：

- 根据订单规模、成交量和市场冲击模型估算不同资金规模下的额外冲击成本；
- 输出容量估计和 alpha 衰减曲线；
- Run Report 会展示容量摘要；缺少市场数据时会给出 warning，不中断报告。

容量分析是日频近似，不使用 order book，不改变真实交易约束或撮合规则。

## 数据质量

回测前会做轻量级 `DataQualityReport` 检查：

- 空数据；
- 日期重复或未升序；
- OHLC 字段缺失；
- close 缺失；
- volume 全为 0；
- 非正价格；
- high < low；
- close 不在 high/low 区间内。

出现 error 时会中止本次回测；warning 只提示不阻断。页面会展示每个标的的数据质量摘要。

## Run Artifacts

每次回测可以导出到：

```text
results/runs/{run_id}/
```

默认会保存：

- `config.json`
- `equity_curve.csv`
- `position_history.csv`
- `orders.csv`
- `rebalances.csv`
- `rebalance_plans.csv`
- `rebalance_audit.csv`
- `performance_summary.json`
- `trades.csv`
- `benchmark.csv`（启用 benchmark 时）
- `data_quality.csv`
- `report.html`（QuantStats 成功时）

页面里的“导出”页签可以直接导出当前 run。

## Run History / Experiment Manager

页面中的“历史回测 / Run History”页签默认读取：

```text
results/runs.sqlite
```

每个 run 仍然对应一个 `results/runs/{run_id}/` 目录，但 Run Index 先查 `results/runs.sqlite`，必要时会补录文件系统中存在但数据库里缺失的 run。SQLite 只做加速索引层，不影响策略、风控、撮合或执行结果。

Run Index 会读取：

- `config.json`
- `performance_summary.json`
- `orders.csv`
- `rebalances.csv`
- `benchmark.csv`（可选）

Run Index 字段包括：

- `run_id`
- `created_at`
- `title`
- `notes`
- `tags`
- `favorite`
- `archived`
- `strategy_id`
- `start_date`
- `end_date`
- `symbols`
- `data_provider`
- `total_return`
- `annual_return`
- `max_drawdown`
- `sharpe`
- `benchmark_type`
- `benchmark_total_return`
- `strategy_excess_return`
- `order_count`
- `rebalance_count`
- `rejected_order_count`
- `partially_filled_order_count`
- `run_score`
- `run_dir`
- `status`
- `metadata_status`
- `warnings`

状态规则：

- `ok`：关键文件可读取。
- `incomplete`：缺少部分 artifact，例如 `orders.csv` 或启用 benchmark 但缺少 `benchmark.csv`。
- `error`：关键 JSON 损坏，当前 run 会被标记但不会影响其他 run。

每个 run 可以有一个可选的 `metadata.json`：

```json
{
  "run_id": "20240101_120000_monthly_momentum",
  "title": "baseline",
  "notes": "lookback=60, real constraints on",
  "tags": ["etf", "momentum", "baseline"],
  "favorite": true,
  "archived": false,
  "batch_id": "20240101_130000_batch",
  "parameter_set": {"lookback": 60, "top_n": 2},
  "created_at": "2024-01-01 12:00:00",
  "updated_at": "2024-01-01 12:10:00"
}
```

如果 `metadata.json` 不存在，Run Index 会使用默认 metadata，`metadata_status=missing`，不会影响扫描。页面支持编辑 `title`、`notes`、`tags`，并用 `favorite`、`archived`、tags 做过滤；默认隐藏 archived run。

`run_score` 是一个轻量排序辅助，不是投资建议。当前公式：

```text
run_score = annual_return - abs(max_drawdown) + 0.5 * sharpe
```

如果缺少 `annual_return`、`max_drawdown` 或 `sharpe`，`run_score` 为空。

Run Comparison 支持选择多个 run，输出：

- 指标对比表；
- 多 run 净值曲线；
- 多 run 回撤曲线；
- 订单数、调仓数、拒单数、部分成交数对比；
- 简单排名；
- `run_index.csv` 和 `run_comparison_metrics.csv` 下载。

净值曲线对齐规则：当前 MVP 使用 inner join，只保留所有被选 run 共同拥有的日期，避免用补值制造看似连续但实际不可比的曲线。

Config Diff 支持选择两个 run，对 `config.json` 做递归比较，输出：

- `path`
- `run_a_value`
- `run_b_value`
- `change_type`：`added`、`removed`、`changed`

嵌套 dict 会递归比较，list 按整体值比较。

Current Run vs 历史最佳支持从 Run Index 中选一个 current run，再按以下指标找 best：

- `total_return`
- `annual_return`
- `sharpe`
- `max_drawdown`
- `strategy_excess_return`
- `run_score`

默认会排除 archived run，也可选择仅同策略比较。输出 current 值、best 值、差异、当前排名和候选数量。

## Run Report Page

“Run Report / 单次实验报告”用于选择一个历史 run，并从该 run 的 artifacts 生成结构化实验报告。报告逻辑位于 `src/analysis/run_report.py`，只读取历史文件，不影响回测执行。

报告包含：

- Run 基本信息：`run_id`、metadata、策略、日期、标的、数据源、benchmark 类型；
- 配置摘要：策略参数、回测参数、数据源、市场规则、现金策略、风险约束和 benchmark 配置；
- 绩效摘要：收益、年化、最大回撤、Sharpe、Sortino、Omega、Calmar、月度胜率、回撤持续时间、交易胜率、Profit Factor、净值起止日期和行数；
- Benchmark 摘要：benchmark 收益、最大回撤、超额收益和最终比值；
- 交易与执行摘要：订单数、买卖单数、拒单数、部分成交数、佣金、买卖金额和调仓次数；
- 风险约束摘要：风险调整次数、常见风险规则、被调整最多的标的和 raw/constrained 差异；
- 市场约束摘要：停牌、涨停买入、跌停卖出、成交量、现金不足、lot_size 和滑点影响；
- 调仓复盘摘要：最近调仓、gap 最大调仓、拒单最多调仓、部分成交最多调仓和 summary；
- 数据质量摘要：每个 symbol 的 status、warning/error 数量、行数和日期范围；
- Current vs Best Run：按 `run_score` 或其他指标比较当前 run 和历史最佳；
- Key Findings：基于真实 artifact 的规则化摘要。

Run Report 支持下载：

- Markdown 报告；
- JSON 报告数据。

Key Findings 只用真实数据生成，例如 benchmark 超额收益、最大回撤、拒单原因、风险调整次数、数据质量 warning/error 和历史排名。缺少 artifact 时不会编造结论，而是在 findings 或 warnings 中说明缺失。

容错规则：缺少 `config.json`、`performance_summary.json`、`benchmark.csv`、`data_quality.csv`、`rebalance_audit.csv`、`orders.csv`、`equity_curve.csv`，或出现空 CSV / 损坏 JSON 时，报告不会崩溃，会记录 warning 并尽量返回已有部分。

## Research Workflow MVP

本阶段补齐研究流程的横向能力：新增基础策略、批量回测、配置预设和参数实验对比。所有结果继续落到现有 run artifacts、Run History 和 Run Report，不引入数据库，也不做自动寻优器。

### Batch Runner

`src/experiments/batch_runner.py` 提供顺序执行的轻量 Batch Runner。它接收：

- `base_config`：单次回测基础配置；
- `parameter_grid`：参数网格；
- `run_callable`：实际执行一次回测并返回 `BatchRunPayload` 的函数。

`parameter_grid` 是 JSON / dict 形式，例如：

```json
{
  "lookback": [20, 60, 120],
  "top_n": [1, 2, 3],
  "market_rules.slippage_bps": [0, 5, 10]
}
```

不带点号的常见策略参数会写入 `strategy_params`；带点号的路径会写入对应嵌套配置。Batch Runner 只顺序展开组合，不并行、不自动寻优。每个成功 run 都通过现有 `export_backtest_run()` 保存到：

```text
results/runs/{run_id}/
```

并在 `metadata.json` 中记录：

- `batch_id`
- `parameter_set`
- `tags` 中追加 `batch:{batch_id}`

batch 汇总保存到：

```text
results/batches/{batch_id}/batch_summary.csv
```

`batch_summary.csv` 字段包括：

- `batch_id`
- `run_id`
- `status`
- `parameter_set`
- `error`
- `total_return`
- `max_drawdown`
- `sharpe`
- `annual_return`
- `run_score`

单个 run 失败会记录 `status=error` 和 `error`，不会中断整个 batch。

### Config Presets

配置预设位于：

```text
configs/presets/{preset_name}.json
```

`src/config_presets.py` 提供：

- `list_presets()`
- `load_preset(name)`
- `save_preset(name, config)`
- `delete_preset(name)`
- `validate_preset(config)`

预设字段覆盖策略、标的、日期、资金、手续费、策略参数、市场约束、现金策略、风险约束、benchmark 和数据源。页面 sidebar 可以选择 preset、查看 JSON、保存当前配置和删除本地 preset。内置示例包括：

- `baseline_etf_momentum`
- `realistic_constraints`
- `conservative_risk_control`
- `equal_weight_baseline`

### Experiment Comparison

`src/analysis/experiment_comparison.py` 读取 `results/batches/{batch_id}/batch_summary.csv`，并可合并 SQLite Run Index 中的策略、交易次数、拒单、部分成交等指标。页面的 “Batch Experiments / 批量实验” 页签支持：

- 查看历史 batch 列表；
- 展示 `batch_summary`；
- 按 `run_score`、Sharpe、总收益或最大回撤排序；
- 对单个参数做 groupby 均值分析；
- 下载 `batch_summary.csv` 和 `parameter_effect_summary.csv`。

参数效果 MVP 只做简单分组均值，例如按 `lookback` 汇总平均 `total_return`、`max_drawdown`、`sharpe`、`annual_return` 和 `run_score`。它只分析历史结果，不修改 run，不影响策略或回测执行。表格里会附加 Bonferroni / FDR 显著性标记，但只是提示，不会自动剔除参数。

### Batch Launch

“Batch Experiments / 批量实验”页签现在支持直接启动轻量 batch。页面会基于三种来源生成 `base_config`：

- 当前页面配置；
- Config Preset；
- 手动 JSON。

`parameter_grid` 使用 JSON 输入，支持点路径写法，例如：

```json
{
  "strategy_params.lookback": [20, 60, 120],
  "strategy_params.top_n": [1, 2, 3],
  "market_rule.slippage_bps": [0, 5],
  "portfolio_constraints.max_position_weight": [0.3, 0.5]
}
```

页面会预览组合数量。当前 MVP 为同步顺序执行，启动后页面会等待 batch 完成，不做后台任务系统，也不做并行调度。batch 运行会写入：

- `results/batches/{batch_id}/batch_summary.csv`
- `results/batches/{batch_id}/batch_metadata.json`
- `results/batches/{batch_id}/batch_report.md`

`batch_metadata.json` 至少包含：

- `batch_id`
- `title`
- `notes`
- `tags`
- `created_at`
- `completed_at`
- `status`
- `total_runs`
- `succeeded_runs`
- `failed_runs`
- `base_config_summary`
- `parameter_grid`
- `best_run_id`
- `best_metric`
- `warnings`

`batch_report.md` 是 batch 级 Markdown 报告，包含 batch 基本信息、参数网格摘要、结果摘要、参数效果摘要、风险和执行摘要、Key Findings 和 warnings。Batch Launch 不是自动优化器，只是顺序展开参数组合并保存结果。

## 测试

```powershell
python -m compileall .
pytest
python -c "import app"
```

测试覆盖：

- 策略注册表能发现 `MonthlyMomentumRotationStrategy`
- 策略注册表能发现 `BuyAndHoldStrategy`
- 新增研究策略能在注册表发现，并在 deterministic mock 数据上生成预期权重
- 月度动量策略能在 mock 数据上生成目标权重
- 买入持有策略能在 mock 数据上生成目标权重
- 数据清洗函数能把中文 OHLCV 字段转换成标准字段
- CSVDataProvider 能读取英文和中文字段 CSV
- CSVDataProvider 支持日期过滤和清晰错误
- CSVDataProvider + 两个策略都能跑通回测引擎
- 固定 CSV fixture 下月初调仓日期、动量排名、目标权重、订单成交时点、净值曲线和手续费方向
- 真实交易约束下停牌、涨停买入、跌停卖出、滑点、成交量限制、lot_size 和现金不足
- 换仓执行一致性：卖出优先、卖出失败不释放现金、部分成交、cash buffer、手续费/滑点缩量
- 组合风险约束：单标最大权重、最小现金、禁买禁卖、最大换手、回撤降仓、raw/constrained 集成记录
- 调仓复盘 audit：正常调仓、风险调整、拒单、部分成交、现金不足和 CSV 导出
- 持仓历史、Benchmark 对比、Run artifacts 导出和数据质量检查
- Run History：fake runs 扫描、缺失文件、损坏 JSON、指标统计和 CSV 导出
- Run Comparison：多 run 净值 inner join 对齐、回撤曲线、指标对比和缺失净值容错
- Run Report：完整报告、缺失 artifact、损坏 config、Markdown 导出、key findings 和 best-run 集成
- Batch Runner：参数网格展开、成功导出、失败不中断和 batch summary 保存
- Batch Launch：base_config 来源、点路径 parameter_grid、同步顺序执行和 batch metadata/report 导出
- 回测可信度：Walk-Forward、Monte Carlo、多重检验和过拟合检测都能在本地运行
- Config Presets：保存、加载、列出、删除、字段校验和损坏 JSON 处理
- Experiment Comparison：batch 读取、排序、参数效果分析和 CSV 安全性
- 绩效分析函数能处理简单净值序列、Sortino、Omega、回撤持续时间、月度胜率和连续亏损月份
- 交易统计函数能处理正常输入、空表、字段缺失、全盈利、全亏损和无平仓交易
- `app.py` 可 import，且 import 时不会运行回测
- 自定义测试策略只通过注册表即可进入默认 engine 路径

可靠性 fixture 位于：

```text
tests/fixtures/csv/AAA.csv
tests/fixtures/csv/BBB.csv
tests/fixtures/csv/CCC.csv
```

这组数据覆盖 2024 年 1 月到 3 月，人工构造出：

- `2024-01-05`：首次可计算动量并触发信号，top_n=1 选择 `AAA`。
- `2024-02-01`：月初信号，选择 `BBB`。
- `2024-03-01`：月初信号，选择 `CCC`。

可靠性测试不依赖 AKShare 或网络。

## 生产运维

Phase 23 增加了日志、调度、告警和健康检查基础设施，为后续模拟交易和实盘前的可观测性做准备。所有运维工具只记录、触发任务和发送通知，不改变策略信号、风险约束、撮合规则或 run_score。

### 结构化日志

结构化日志位于 `src/logging/logger.py`，通过 `get_logger(name)` 获取 logger。默认写入 `logs/quant_trading.log`，同时输出到控制台，格式为：

```text
[timestamp] [level] [module] message
```

日志使用标准库 `TimedRotatingFileHandler` 按日期轮转，默认保留最近 30 天。回测、数据获取、风险调整、市场约束和 Batch Runner 的关键路径会记录开始、结束、失败和约束触发信息。

### 决策审计日志

审计日志位于 `src/logging/audit.py`，由 `AuditLogger` 写入 `logs/audit/audit_YYYYMMDD.jsonl`。每行是一个 JSON 对象，便于后续排查“信号如何变成订单”：

- `signal_generated`：策略日期、策略 ID、原始目标权重。
- `risk_adjustment`：风险约束调整前后权重和触发规则。
- `orders_generated`：调仓时计划生成的订单。
- `market_constraint`：市场约束导致的拒单、跳过或调整原因。
- `execution_result`：实际订单状态、成交、费用和约束字段。

### 任务调度

调度器位于 `src/scheduler/`，基于 APScheduler。配置文件为 `configs/scheduler.json`，未配置时系统仍可正常启动。

支持任务类型：

- 定时任务：例如每天 17:00 执行数据更新。
- 间隔任务：例如每 30 分钟运行一次健康检查。

内置任务：

- `daily_data_update`：更新指定标的池行情。
- `daily_signal_compute`：计算指定策略的信号准备状态。
- `daily_report`：汇总最近 run。
- `health_check`：检查数据源、数据库、数据新鲜度和磁盘空间。

调度器只负责触发任务，不做自动寻优、自动交易或实盘干预。

### 告警通知

通知系统位于 `src/notifications/`，配置文件为 `configs/notifications.json`。未配置时默认使用：

- `ConsoleChannel`：控制台输出。
- `FileChannel`：写入 `logs/notifications.log`。

可选渠道包括 SMTP Email 和通用 HTTP Webhook。测试和默认运行不会发送真实邮件或 webhook。告警用于提示数据获取失败、任务失败、健康检查异常等情况，不会自动修改策略、仓位或回测结果。

### 健康检查

健康检查位于 `src/scheduler/health.py`，输出 `HealthReport`：

- DuckDB 行情库状态；
- SQLite run/batch 索引状态；
- 最近行情更新时间；
- `data/` 和 `logs/` 目录磁盘空间。

Streamlit 的 `System / 系统管理` 页面可以查看最近日志、审计事件、调度配置、通知日志，并手动运行健康检查。

## 模拟交易

Phase 24 增加了 Paper Trading 和策略运行监控，用于在真实市场节奏下验证策略。它是日终批处理模拟系统，不接真实券商、不自动下单，也不改变回测引擎或策略接口。

### Paper Trading 流程

Paper Trading 代码位于 `src/paper_trading/`：

- `PaperPortfolio` 维护现金、持仓和净值历史。
- `PaperTradingSession` 管理一个模拟交易会话的配置、状态和 artifact。
- `PaperTradingEngine` 负责日终流程：更新数据、生成信号、应用风险约束、生成模拟订单、执行成交、更新组合状态、写入审计日志。

每个 session 存储在：

```text
results/paper_trading/{session_id}/
```

目录下包含：

- `config.json`：session 元数据和策略配置；
- `portfolio_state.json`：当前现金、持仓和净值历史；
- `trades.csv`：模拟订单和成交记录；
- `equity_curve.csv`：净值曲线；
- `daily_log.jsonl`：每日决策日志。

当前执行模型是日终模拟，默认使用可用行情的收盘价模拟成交，并复用现有 `PortfolioConstraintEngine` 和市场约束/费用/滑点模型。

### 页面使用

Streamlit 的 `Paper Trading / 模拟交易` tab 提供：

- 创建新 session：选择策略、标的池、初始资金和交易成本；
- 查看已有 session：状态、创建时间、当前净值和运行天数；
- 暂停、恢复、停止 session；
- 手动运行某日信号；
- 查看目标权重、模拟订单、成交结果、当前持仓、净值曲线和绩效指标。

### 衰减监控

策略衰减监控位于 `src/analysis/decay_monitor.py`。`DecayMonitor` 计算：

- 滚动 Sharpe；
- 相对 benchmark 的滚动 alpha；
- Paper Trading 净值相对回测预期净值的偏离；
- Paper 最大回撤是否超过回测最大回撤。

当滚动 Sharpe 低于阈值、回测偏离度过大或最大回撤突破回测水平时，系统生成告警，并可通过通知系统发送。衰减监控只做分析和告警，不自动停止策略或改仓。

### 情景分析

情景分析位于 `src/analysis/scenario.py`。`ScenarioAnalyzer` 根据 benchmark 的滚动收益和波动率把市场分为：

- `bull`：牛市；
- `bear`：熊市；
- `range`：震荡；
- `high_volatility`：高波动。

输出每类环境下的策略收益、Sharpe、最大回撤、时间占比，以及表现最好/最差的环境。情景分析只做事后分析，不改变策略行为。

### 调度任务

调度器新增两个 Paper Trading 任务：

- `paper_trading_daily_run`：运行所有 active/running 的 Paper session；
- `paper_trading_decay_check`：批量检查 Paper session 的衰减告警。

这些任务可以写入 `configs/scheduler.json` 由现有调度器触发。调度器只负责触发，不做自动交易。

## 订单管理与风控

Phase 26 增加了 OMS、合规预检、实时风控、Kill Switch 和手动干预接口，为模拟交易和未来实盘接入提供统一安全闸门。OMS 只接入 Paper Trading 和未来 broker adapter；历史回测仍保持原有撮合路径，不经过 OMS。

核心模块位于 `src/oms/`：

- `order.py`：定义 `Order`、`OrderDirection`、`OrderType` 和 `OrderStatus` 状态机。
- `order_book.py`：维护订单状态簿，支持按标的、方向、状态查询。
- `manager.py`：`OrderManager` 是订单统一入口，负责提交、预检、提交执行、取消、超时和重试。
- `pretrade.py`：`PreTradeChecker` 执行 ST 禁买、集中度、流动性、最大单笔金额、持仓数量和冻结标的检查。
- `risk_control.py`：`RealTimeRiskController` 检查日内亏损、单笔亏损、异常订单和净值回撤熔断。
- `kill_switch.py`：`KillSwitch` 持久化紧急停止状态，激活后拒绝新订单并取消未成交订单。
- `manual.py`：`ManualOverride` 支持手动下单、取消订单、冻结和解冻标的。

订单状态机：

```text
CREATED -> PENDING_RISK -> APPROVED -> SUBMITTED -> PARTIAL_FILL -> FILLED
                         -> REJECTED              -> CANCELLED
```

Paper Trading 的日终订单现在会先生成候选订单，再通过 OMS 提交。OMS 通过后仍使用现有模拟成交和 `PaperPortfolio` 更新持仓；被 Kill Switch 或预检拒绝的订单会写入 `trades.csv`，并保留 `order_id`、`oms_status`、`reject_reason` 等字段。

Kill Switch 状态保存到：

```text
results/oms/kill_switch.json
```

Streamlit 页面提供：

- `Paper Trading / 模拟交易`：展示带 OMS 状态的订单列表，并提供手动订单沙箱。
- `System / 系统管理`：展示 Kill Switch 状态、激活/解除按钮、实时风控状态和预检默认配置。

当前限制：

- Kill Switch 只停止新订单并取消活跃订单，不自动平仓。
- OMS 不接真实券商，不自动下单。
- 实时风控是日终 / 低频运行时检查，不做毫秒级高频风控。
- 手动干预必须留痕，但不绕过预检、风控或 Kill Switch。

## Broker 对接

Phase 27 增加了 Broker Adapter 抽象、模拟券商、对账、执行算法和 TCA，打通 OMS 到券商接口的标准路径。本阶段不实现真实券商连接，所有测试和 Paper Trading 默认使用本地 `SimulatedBroker`。

Broker 代码位于 `src/broker/`：

- `base.py`：定义 `BrokerAdapter` 抽象接口和标准数据模型：`OrderAck`、`BrokerOrderStatus`、`Position`、`AccountBalance`、`Trade`。
- `simulated.py`：`SimulatedBroker`，维护本地现金、持仓、订单和成交，可配置部分成交比例。
- `adapter_registry.py`：`BrokerRegistry`，默认注册 `simulated`。
- `reconciliation.py`：`ReconciliationEngine`，对比内部持仓/现金和 broker 返回结果。
- `execution_algo.py`：`TWAPAlgo` 拆单计划生成；`VWAPAlgo` 预留接口。
- `qmt.py` / `ibkr.py`：真实券商 adapter 占位，不连接任何外部 SDK。

OMS 集成路径：

```text
OrderManager
  -> PreTradeChecker
  -> broker_adapter.submit_order(order)
  -> broker 状态同步
  -> OMS OrderStatus 更新
```

如果 `OrderManager` 没有配置 broker adapter，会保持原有本地 auto-fill 行为，便于测试和兼容旧路径。Paper Trading 默认创建 `SimulatedBroker`，订单通过 OMS 提交后再根据 broker 回报更新 `FILLED` 或 `PARTIAL_FILL`。

对账：

- `reconcile_positions(internal_positions, broker_positions)` 输出数量一致、数量不一致、内部有券商无、券商有内部无。
- `reconcile_balance(internal_cash, broker_balance)` 支持现金容忍误差，默认 0.01 元。
- 差异会写入审计日志，并通过通知系统发出 WARNING。
- 调度任务 `broker_reconciliation_check` 可用于每日收盘后运行本地模拟对账。

执行算法：

- `TWAPAlgo` 只生成拆单计划，不做盘中实时调度。
- 子订单包含 parent order id、数量和计划提交时间。
- 大单是否拆分由 OMS / broker 调用方显式决定，不会自动改变策略信号。

TCA 位于 `src/analysis/tca.py`：

- 计算 arrival price 与 execution price 偏离；
- 计算 implementation shortfall；
- 拆分佣金、印花税、过户费、滑点成本；
- 输出执行质量评分、按标的和方向聚合结果。

Run Report 和 Paper Trading 复盘会展示 TCA 摘要。TCA 只评估执行质量，不影响 run_score、回测排序或交易行为。

## 灾备与运维

Phase 28 增加了本地灾备、恢复检查、版本记录和统一运维 Dashboard。灾备模块只记录和恢复状态，不改变策略、回测撮合、OMS 风控或交易决策。

核心模块位于 `src/recovery/`：

- `checkpoint.py`：`CheckpointManager` 将关键状态写入 `data/checkpoints/`，JSON 格式包含 `timestamp`、`module`、`state_data` 和 `version`。
- `recovery.py`：`RecoveryManager` 通过 runtime lock 和 checkpoint 检查异常关闭，恢复 OMS / Paper Trading 状态，并把未确认的 `SUBMITTED` 订单标记为 `UNKNOWN` 等待人工确认。
- `backup.py`：`BackupManager` 做文件级本地备份，默认备份 DuckDB、SQLite、`configs/`、Paper Trading session 和 OMS 状态到 `data/backups/`。
- `versioning.py`：`VersionTracker` 记录 git commit（如果可用）、策略文件 MD5、配置文件 hash 和时间戳。

Checkpoint 接入点：

- OMS `OrderBook` 状态变更后可写入 `oms_order_book` checkpoint。
- Paper Trading 每日运行后写入 `paper_trading` checkpoint。
- 调度任务执行后写入 `scheduler` checkpoint。

备份与恢复：

- `daily_backup`：每日文件级备份；
- `checkpoint_cleanup`：清理旧 checkpoint；
- `backup_cleanup`：清理旧备份；
- 恢复检查不会自动重复下单，所有未确认订单需要人工确认。

版本信息：

- 回测导出时会写入 `results/runs/{run_id}/version_info.json`。
- Paper Trading session 创建时会写入 `results/paper_trading/{session_id}/version_info.json`。
- Run Report 会展示版本信息。若当前目录不是 git 仓库，会降级为仅记录文件 hash 和时间戳。

System / 系统管理页面新增运维概览和灾备恢复面板：

- 活跃 Paper Trading session、持仓汇总、今日订单、Kill Switch 状态；
- 最近 ERROR / CRITICAL 日志；
- 最近备份、checkpoint 列表；
- 一键健康检查、一键备份、恢复检查和旧 checkpoint 清理。

## 盘中数据与实时监控

Phase 29 增加了盘中数据推送基础设施。它只服务于监控、实时风控输入和未来日内研究通道，不改变日频策略、因子框架、回测引擎或 run_score。

核心模块位于 `src/data/realtime/`：

- `quote.py`：`Quote` 和 `QuoteSnapshot` 标准化盘中行情快照；
- `base.py`：`RealtimeDataProvider` 接口，定义订阅、快照、启动停止和行情回调；
- `akshare_realtime.py`：`AKShareRealtimeProvider`，使用 AKShare A 股实时快照接口轮询，默认 10 秒，强制不低于 5 秒；
- `registry.py`：实时数据 provider 注册表；
- `event_bus.py`：同步 `EventBus`，支持 `QUOTE_UPDATE`、`BAR_COMPLETE`、`RISK_ALERT` 和 `ORDER_STATUS_CHANGE`；
- `intraday_bars.py`：`IntradayBarBuilder`，把连续 `Quote` 聚合为 1/5/15 分钟 K 线。

分钟 K 线存储在 DuckDB 的 `intraday_bars` 表：

- 字段包含 `symbol`、`timestamp`、OHLC、`volume`、`amount` 和 `bar_interval`；
- `MarketDB.upsert_intraday_bars()` 写入或覆盖同一标的同一分钟同一 interval 的 bar；
- `MarketDB.load_intraday_bars()` 查询历史分钟数据；
- `MarketDB.delete_old_intraday_bars()` 默认按 30 天保留策略清理旧数据；
- 调度任务 `intraday_bar_cleanup` 可定期触发分钟数据清理。

实时风控增强在 `src/oms/risk_control.py`：

- `RealTimeRiskController.update_market_data(quotes, portfolio)` 用最新行情重估 Paper Trading 持仓市值、日内亏损和回撤；
- `start_monitoring(realtime_provider, portfolio, check_interval_seconds=30)` 注册行情回调，按间隔持续检查；
- 风控规则本身不变，触发后仍只告警或激活 Kill Switch，不改仓、不改策略、不重复下单。

执行算法增强在 `src/broker/execution_algo.py`：

- `TWAPAlgo.schedule_execution(order, realtime_provider, broker_adapter)` 根据拆单计划逐个读取最新报价并提交子单；
- 缺少实时报价或价格异常时停止剩余子单；
- 本阶段只做同步调度 MVP，不实现异步队列、高频执行或盘中策略。

页面集成：

- System / 系统管理新增“盘中监控”页签；
- Paper Trading 新增“盘中监控”页签；
- 页面可手动刷新行情快照，展示实时持仓盈亏、Kill Switch / 风控状态和订阅标的报价。

## 交易日历

Phase 30 增加了 A 股交易日历基础设施，用于调度、Paper Trading、T+1 结算和盘中行情时段判断，不改变策略接口、回测撮合或 run_score。

核心模块位于 `src/data/calendar.py`：

- `TradingCalendar`：判断交易日、上一/下一交易日、区间交易日数量和 A 股交易时段；
- `ExchangeCalendar`：当前支持 `SSE` / `SZSE`，`HKEX` / `NYSE` 仅预留；
- 数据优先级为本地 `data/calendar/sse_calendar.csv`、AKShare `tool_trade_date_hist_sina()`、内置规则 fallback；
- 缓存有效期默认 1 年，AKShare 获取失败时只 warning 并使用规则推算。

系统接入点：

- 调度任务 `daily_data_update`、`daily_signal_compute`、`paper_trading_daily_run`、`paper_trading_decay_check` 和 `broker_reconciliation_check` 会在非交易日跳过；
- `PaperTradingEngine.run_daily()` 在非交易日返回空运行结果并记录 `non_trading_day` warning；
- 股票 T+1 使用 `next_trading_day()` 判断，周五买入会到周一才允许卖出，跨节假日同理；
- `AKShareRealtimeProvider` 使用日历判断交易日和 9:30-11:30、13:00-15:00 交易时段；
- Data Management 页面新增交易日历区域，可查看覆盖范围、今日状态并手动刷新缓存。

## 多资产支持

Phase 25 增加了多资产交易规则基础设施，让 ETF、A 股股票和指数能在同一套研究系统中被明确区分。策略接口保持不变，策略仍然只输出 `target_weights`；资产差异由 market/engine 层处理。

### AssetType 体系

资产类型定义在 `src/market/asset_type.py`：

- `ETF`：可交易，默认 T+0，10% 涨跌幅参考，无印花税。
- `STOCK`：可交易，默认 T+1，主板 10%，创业板/科创板 20%，ST 5%。
- `INDEX`：不可交易，只用于 benchmark 或参考序列。
- `FUTURE`：预留类型，本阶段不实现期货交易规则。

`AssetProfile` 描述每类资产的交易属性：

- `settlement`：结算周期；
- `price_limit_pct`：涨跌停幅度；
- `lot_size`：最小交易单位；
- `allow_st`：是否允许 ST；
- `default_fee_schedule`：默认费率配置；
- `tradable`：是否可交易。

常用入口：

```python
from src.market import get_asset_type, get_asset_profile

asset_type = get_asset_type("600000")
profile = get_asset_profile("300750")
```

### A 股规则

股票交易规则按标的代码自动识别：

- `600000` 等主板股票：10% 涨跌停，T+1。
- `300750` 创业板：20% 涨跌停，T+1。
- `688001` 科创板：20% 涨跌停，T+1。
- `ST600000` 或 registry 标记为 ST：5% 涨跌停，默认不进入可交易池。
- `510300` 等 ETF：10% 涨跌停参考，保持 ETF 兼容行为。
- `000300` 等指数：标记为不可交易。

`MarketRule.asset_type_override` 支持：

- `auto`：按标的代码自动识别；
- `etf` / `stock` / `index`：统一按指定资产类型处理。

Streamlit 的“真实交易约束”面板会展示标的池资产类型分布，并允许选择自动检测或统一覆盖。

### 费率差异

默认费率预设定义在 `src/market/fees.py`：

- `ETF_FEE_SCHEDULE`：ETF 无印花税，默认免最低佣金。
- `STOCK_FEE_SCHEDULE`：股票最低佣金 5 元，卖出单边印花税 0.05%，沪市过户费 0.001%，深市免。

订单记录会写入 `asset_type` 字段，Run Report 的交易与执行摘要会展示资产类型分布和各资产类型费用汇总。

### UniverseProvider 扩展

`UniverseProvider.get_tradable_symbols(date, asset_type=None)` 支持按资产类型过滤。ST 股票默认排除，可通过 `include_st=True` 显式包含。

## 当前限制

- 数据源支持 AKShare ETF/A 股股票/指数日线、本地 CSV 日线，以及 AKShare 轮询式盘中快照；分钟 K 线仅用于监控和研究存储，不参与日频回测。
- 仅实现 Backtrader 回测引擎。
- 月度动量策略当前只支持月度调仓和等权。
- 早期研究策略仍是基础规则策略；多因子策略当前只是 MVP 组合构建链路。
- 多因子策略和组合优化器是研究 MVP，不做因子中性化、Black-Litterman 或自动寻优。
- 策略沙箱只是 `MultiFactorStrategy` 的页面快捷入口，不是独立策略运行时。
- 行情缓存和 run / batch 索引已引入 DuckDB / SQLite，本地嵌入式数据库只是加速层。
- 暂不接入实盘下单。
- 当前 market order 在下一根 bar 开盘撮合，未实现更细粒度的成交模型。
- 真实交易约束是 MVP 近似实现，不覆盖完整交易所撮合细节。
- 组合风险层只做简单线性规则，不做行业暴露、因子暴露、VaR 或优化器。
- 调仓复盘 audit 是规则化解释，使用每次调仓后的实际持仓快照。
- Benchmark 只是分析层对比，不参与回测决策。
- run artifacts 只做结果归档，并同步写入 SQLite 索引表。
- Run History 以 `results/runs.sqlite` 为主索引，文件系统只作为补录和 fallback。
- Run Comparison 当前使用共同日期 inner join，对日期覆盖差异很大的 run 会缩短可比区间。
- metadata 只是本地文件备注，不做权限、多人协作或冲突合并。
- Config Diff 只比较 `config.json`，不比较全部 artifact。
- Current vs Best Run 只做指标层轻量比较，不代表参数优化器。
- Run Report 是历史 artifact 的规则化报告，不做复杂收益归因、行业归因或因子归因。
- Batch Runner 是顺序批量执行工具，不做并行调度、自动寻优或失败重试。
- Batch Launch 也是同步顺序执行，页面会阻塞等待结果，当前没有后台任务队列。
- Config Presets 只是 JSON 文件管理，不做复杂配置迁移。
- Experiment Comparison 只做批量结果表格对比和简单参数分组；统计可信度工具只做提示，不自动剔除参数。
- Batch Report 是 batch 级规则化报告，不会改变任何 run 的结果。
- 回测可信度工具是事后分析工具，不是机器学习、自动寻优器或实盘决策系统。
- 数据质量检查只做基础告警，不是完整数据治理系统。
- QuantStats 报告生成失败时会提示警告，但不会中断回测。

## 常见报错

### `ModuleNotFoundError`

依赖未安装：

```powershell
python -m pip install -r requirements.txt
```

### AKShare 获取失败

可能原因：

- 网络不可用；
- AKShare 接口临时变动；
- ETF 代码输入错误；
- 日期区间没有数据。

处理方式：

1. 确认网络可访问；
2. 更新 AKShare；
3. 删除 `data/cache` 下相关缓存；
4. 缩小日期范围重试。

### 缓存损坏

系统会尝试删除坏缓存并重新拉取。如果仍失败，可手动删除 `data/cache` 后重试。

### QuantStats 报告失败

不会影响核心回测结果。可先关闭“生成 QuantStats 报告”，确认回测能跑通，再排查 QuantStats 和 matplotlib 相关依赖。

## 后续方向

- 增加更多 provider 的同契约验收，例如数据库或 Tushare。
- 增加更完整的 batch 启动页面和运行进度展示。
- 增加实验报告对 batch 维度的 Markdown 汇总。
- 增加更细的参数效果可视化，但不进入自动寻优。
- 后续再考虑数据库、实盘、优化和机器学习。
