# Kairos-Q

Kairos-Q 是一个本地运行的量化研究与模拟交易系统，覆盖数据获取、策略回测、因子研究、批量实验、Paper Trading、OMS 风控、模拟 Broker、对账、TCA、日志调度和运维面板。

本分支优先支持港股、美股日线研究，同时保留 A 股 ETF / 股票 / 指数，关闭盘中监控入口，不接入真实券商、不自动实盘下单。新增自选日线缓存与 macOS 启动方式，见文末“日线模式分支：macOS”及 [分支说明](docs/daily-mode.md)。

## 快速开始

### 1. 安装基础环境

需要先在电脑上安装：

- Git
- Python 3.10 或更高版本，推荐 Python 3.11/3.12

Windows 用户建议使用 PowerShell。首次运行不需要提前安装 DuckDB、SQLite 或创建数据库，项目会自动创建本地文件数据库。

### 2. 克隆项目

```powershell
git clone https://github.com/Dreamer-Toby/Kairos-Q.git
cd Kairos-Q
```

如果你的本地目录仍叫 `quant trading`，也可以直接进入那个目录运行后续命令。

### 3. 创建虚拟环境

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
```

### 4. 安装依赖

```powershell
python -m pip install -r requirements.txt
```

主要依赖包括 `streamlit`、`pandas`、`numpy`、`scipy`、`duckdb`、`akshare`、`backtrader`、`plotly`、`quantstats` 和 `apscheduler`。

### 5. 启动应用

```powershell
streamlit run app.py
```

浏览器会打开 Streamlit 页面。首页是自选日线工作台，其余研究功能位于左侧中文导航。

### 6. 验证安装

```powershell
python -m compileall .
pytest --tb=short -q
python -c "import app"
```

完整测试大约需要 1-2 分钟。本分支的验证结果见 `docs/daily-mode.md`。

## 数据库和本地目录

项目不依赖外部数据库服务。第一次启动或运行功能时会自动创建本地目录和数据库文件：

```text
data/market.duckdb        # 行情、因子缓存、基本面、行业、外部信号、分钟 K 线
results/runs.sqlite       # 回测 run / batch 索引
results/runs/             # 单次回测 artifacts
results/batches/          # 批量实验 artifacts
results/paper_trading/    # Paper Trading session
results/oms/              # Kill Switch / OMS 状态
logs/                     # 普通日志、审计日志、通知日志
configs/                  # 调度、通知、预设、标的池配置
```

这些文件都是运行时产物，不需要提前准备，也不建议提交到 Git。

如果不想联网，可以使用 CSV 数据源。把本地行情文件放到：

```text
data/csv/{symbol}.csv
```

CSV 支持英文字段：

```csv
date,open,high,low,close,volume,amount
2024-01-02,10,11,9,10.5,1000,10000
```

也支持 AKShare 常见中文字段，例如 `日期,开盘,最高,最低,收盘,成交量,成交额`。

## 页面怎么用

### 首页

入口文件是 `app.py`。它初始化本地目录，通过分组导航组织页面，并展示自选列表、缓存概览、日线 K 线、均线与成交量。

### Backtest / 回测

用于运行日频策略回测。

基本流程：

1. 选择策略，例如月度动量、买入持有、多因子策略。
2. 输入标的池，例如 `510300`、`510500`、`159915`。
3. 选择数据源：AKShare 或 CSV。
4. 配置手续费、滑点、真实交易约束、组合风险约束。
5. 点击运行回测。
6. 查看净值曲线、回撤、指标、订单、持仓、Benchmark 对比和 Run Report。

当前撮合语义固定为：收盘后生成信号，下一根 bar 开盘成交。

### Run History / 历史结果

用于查看历史回测结果。

可以浏览 run 列表、筛选标签、查看指标、比较不同 run、打开 Run Report、查看配置差异和版本信息。

### Batch Experiments / 批量实验

用于批量跑参数组合。

适合回答：

- `lookback=20/60/120` 哪个更稳？
- `top_n=1/2/3` 对收益和回撤有什么影响？
- 不同策略参数在同一数据区间下怎么比较？

Batch Runner 只是顺序展开参数组合，不是自动寻优器。

### Factor Analysis / 因子分析

用于研究因子质量。

支持：

- 动量、波动率、换手、均值回归、PE、PB、市值、外部情绪信号等因子。
- IC / IR。
- 分层收益。
- 因子衰减。
- 多因子相关性。
- 行业中性化、市值中性化、双重中性化。
- 行业暴露分析。

因子分析只做研究，不改变策略和回测结果。

### Strategy Sandbox / 策略沙箱

用于快速组合多个因子和优化器，验证一个多因子策略雏形。

可以选择因子、因子权重、标准化方式、协方差估计和优化器。底层仍复用正式的 `MultiFactorStrategy`、风险层和回测引擎。

### Paper Trading / 模拟交易

用于创建日终模拟交易 session。

支持：

- 创建 session。
- 每日运行策略信号。
- 通过 OMS 提交模拟订单。
- 查看当前持仓、现金、净值曲线、交易记录和绩效。
- 运行策略衰减监控。
- 查看盘中监控区域。

Paper Trading 使用模拟 Broker，不接真实券商，不会真实下单。

### Data Management / 数据管理

用于管理本地数据。

包含：

- DuckDB 行情缓存。
- CSV 数据导入。
- AKShare 数据下载。
- 标的池 registry。
- 公司行为记录。
- 交易日历缓存。
- 行业分类缓存。
- 外部信号 JSON/CSV 导入。

### System / 系统管理

用于运维观察和手动控制。

包含：

- 日志和审计事件。
- 调度任务状态。
- 通知配置和通知日志。
- 健康检查。
- Kill Switch 状态。
- OMS / 风控状态。
- Broker 状态和对账摘要。
- 备份、checkpoint、恢复检查。
- 盘中行情快照和实时风控监控。

## 项目布局

```text
.
├── app.py                    # Streamlit multipage 入口首页
├── pages/                    # Streamlit 多页面入口
├── src/
│   ├── config.py             # 路径、默认参数、运行目录初始化
│   ├── data/                 # 数据源、清洗、缓存、DuckDB、日历、行业、外部信号、盘中数据
│   ├── strategies/           # 策略接口、内置策略、自动发现、策略脚手架
│   ├── factors/              # 因子接口、内置因子、情绪因子、中性化、自动发现
│   ├── engines/              # 回测引擎接口和 Backtrader 适配
│   ├── market/               # 资产类型、交易规则、费用、滑点、执行辅助
│   ├── risk/                 # 组合风险约束
│   ├── optimization/         # 组合优化器和协方差估计
│   ├── analysis/             # 绩效、报告、归因、TCA、可信度、比较、Run/Batch 索引
│   ├── experiments/          # Batch Runner 和参数网格
│   ├── paper_trading/        # 日终模拟交易 session、组合和引擎
│   ├── oms/                  # 订单管理、预检、实时风控、Kill Switch、手动干预
│   ├── broker/               # BrokerAdapter、SimulatedBroker、对账、执行算法
│   ├── scheduler/            # APScheduler 调度任务和健康检查
│   ├── notifications/        # Console/File/Email/Webhook 通知渠道
│   ├── logging/              # 结构化日志和 JSON Lines 审计日志
│   ├── recovery/             # Checkpoint、备份、恢复、版本记录
│   └── visualization/        # Streamlit 页面主体、共用组件、Plotly 图表
├── tests/                    # 自动化测试
├── requirements.txt
└── README.md
```

## 核心概念

### 策略

策略继承 `StrategyBase`，只负责输出目标权重：

```python
generate_target_weights(market_data, current_date, symbols, params, state)
```

策略不能 import `streamlit`、`akshare`、`backtrader`，不能直接下单，不能判断涨跌停、停牌、T+1 或 Kill Switch。

自定义策略放到 `src/strategies/` 后会自动发现。

### 因子

因子继承 `FactorBase`，只负责输出每个 symbol 的截面值：

```python
compute(prices, date) -> pd.Series
```

自定义因子放到 `src/factors/` 后会自动发现。

### 数据源

所有行情数据通过 `DataProvider` 输出标准 OHLCV：

- `open`
- `high`
- `low`
- `close`
- `volume`
- 可选 `amount`

当前支持 AKShare 和 CSV。

### 回测引擎

当前实现是 Backtrader adapter。策略输出目标权重后，会依次经过：

```text
Strategy target_weights
-> PortfolioConstraintEngine
-> market rules / fees / slippage
-> Backtrader execution
-> analysis / exporter
```

历史回测不经过 OMS；OMS 用于 Paper Trading 和未来实盘 Broker。

### OMS 和 Broker

Paper Trading 订单会经过 OMS：

```text
OrderManager
-> PreTradeChecker
-> RealTimeRiskController / KillSwitch
-> BrokerAdapter
-> SimulatedBroker
```

真实券商 adapter 目前是占位，不会连接外部券商 SDK。

## 常用命令

运行应用：

```powershell
streamlit run app.py
```

运行全部测试：

```powershell
pytest --tb=short -q
```

只检查导入：

```powershell
python -c "import app"
```

编译检查：

```powershell
python -m compileall .
```

生成策略骨架：

```powershell
python -m src.strategies.create my_new_strategy
```

## Headless CLI

Phase 34 增加了根目录命令行入口 `cli.py`，用于让 shell、CI 或外部 Agent 直接调用现有回测、批量实验和报告能力。CLI 只做 orchestration，不实现新的策略、回测、OMS 或分析逻辑。

查看帮助：

```powershell
python cli.py --help
python cli.py backtest --help
```

配置文件是普通 JSON，例如：

```json
{
  "strategy_id": "buy_and_hold",
  "symbols": ["510300"],
  "start_date": "2024-01-01",
  "end_date": "2024-03-01",
  "initial_cash": 1000000,
  "data_provider_id": "csv",
  "strategy_params": {}
}
```

单次回测：

```powershell
python cli.py backtest --config configs/example_backtest.json --runs-dir results/runs
```

覆盖配置字段：

```powershell
python cli.py backtest --config configs/example_backtest.json --set strategy_params.lookback=60 --set initial_cash=2000000
```

参数网格预览：

```powershell
python cli.py grid-preview --grid configs/grid.json
```

批量实验：

```powershell
python cli.py batch --config configs/example_backtest.json --grid configs/grid.json --runs-dir results/runs --batches-dir results/batches
```

配置校验：

```powershell
python cli.py validate-config --config configs/example_backtest.json --grid configs/grid.json
```

读取历史 run report：

```powershell
python cli.py report --runs-dir results/runs --run-id 20260508_120000_buy_and_hold
```

构建历史 run index：

```powershell
python cli.py index --runs-dir results/runs
```

输出约定：

- 默认输出 JSON，适合 Agent 或脚本稳定解析。
- `--format text` 输出人读摘要。
- `--output PATH` 可以把结果写入文件。
- `--quiet` 抑制成功输出。
- 错误时返回非 0 exit code，并输出稳定 JSON：`{"ok": false, "error": "...", "exit_code": 2}`。
- `--debug` 只在排查问题时打印 traceback。

## 常见问题

### 启动时没有数据库怎么办？

不用手动建库。`streamlit run app.py` 或调用相关模块时会自动创建 `data/market.duckdb` 和 `results/runs.sqlite`。

### 没有网络能不能用？

可以。使用 CSV 数据源即可。AKShare 数据源需要网络。

### AKShare 报错怎么办？

可能是网络、接口变动、代码错误或日期区间无数据。可以先切换 CSV 数据源，或更新 AKShare：

```powershell
python -m pip install -U akshare
```

### 为什么首页和 Backtest 分开？

Streamlit multipage 应用需要一个根入口 `app.py`，同时会自动识别 `pages/` 目录。现在：

- `app.py` 是首页和初始化入口。
- `pages/01_backtest.py` 是唯一的回测页。

这样不会在侧边栏里出现两个都指向 Backtest 的入口。

### 可以实盘交易吗？

不可以。当前项目有 OMS、Kill Switch、BrokerAdapter 和 SimulatedBroker，但真实券商文件仍是占位。本项目默认不会连接真实券商，也不会真实下单。

## 当前限制

- 主回测是日频，不做分钟级回测。
- 盘中数据只用于监控、风控输入和分钟 K 线研究存储。
- 真实券商 adapter 未实现。
- 不支持港股、美股、期货、期权、融资融券等完整规则。
- Batch Runner 是顺序批量实验，不是自动寻优器。
- 所有分析和报告只解释已有结果，不自动修改策略、仓位或风控参数。

## 免责声明

本项目用于量化研究、工程实验和模拟交易验证，不构成投资建议。任何实盘使用都需要额外的数据校验、风控审查、券商接口测试、权限控制和人工确认。

## 日线模式分支：macOS

`codex/daily-macos` 将首页改为日线工作台。盘中监控入口关闭，不启动实时报价订阅或分钟轮询。原有回测、因子、批量实验、日终模拟交易保留。

在 macOS（Apple Silicon / Intel）安装 Python 3.10+ 后：

```bash
bash scripts/setup.sh
./start.command
```

也可以在 Finder 双击 `start.command`。脚本会切换到项目目录，使用项目 `.venv`，不依赖当前终端所在位置。应用界面在本机浏览器中，服务默认只绑定 `127.0.0.1`。也可使用下方的 macOS 图标启动器。Windows 仍用 `.venv\Scripts\python -m streamlit run app.py`。

### 自选与日线资料库

工作台左侧展示自选列表。点击“＋”按公司名称或代码搜索并添加，点击每项右侧“−”移除；点击股票名称切换图表。新增后自动补齐最近 **5 年**，起点延伸至所在周的周一；已有一年缓存只补历史缺口。可切换日线／周线，观察区间支持 3 个月、6 个月、1 年、3 年、5 年。自选列表和行情保存在 `data/daily.sqlite`，重启后复用。命令行同步使用同一份数据：

```bash
.venv/bin/python -m scripts.sync_daily
```

日线主缓存采用 SQLite WAL，每个“标的、数据源、复权方式、日期”只存一条记录。原 `data/market.duckdb` 继续保存 CSV / 旧行情研究快照、因子、基本面等数据；旧快照不会自动冒充完整日线资料库。首次进入此分支会建立新的完整字段缓存。备份功能包含日线库和自选列表，通过 SQLite backup API 捕获已提交的 WAL 数据。

周线直接从本地日线汇总，不重复请求或另存一份行情。OHLC、成交量、成交额、复权收盘、分红、拆股及资本收益按字段语义聚合；周涨跌幅与振幅重新计算，当前未结束周明确标注。周线下 MA20/MA60 表示 20/60 周。完整日线、周线均可在设置中查看及导出。

每股缓存预算为 **10 MB**（10,000,000 字节），跨数据源和复权序列合计。预算按记录 UTF-8 字节及每行 256 字节存储开销预留计算；SQLite 共享页、空闲页和 WAL 的实际文件大小另行显示。超过预算会回滚此次行情写入、保留旧缓存。周线无需额外磁盘空间。该预算针对 `daily.sqlite`，不包括研究快照、日志及备份。

缓存保留开高低收、成交量、成交额、振幅、涨跌幅、涨跌额、换手率；昨收、涨跌停价和交易状态在源数据提供时保留，缺失不伪造。不同接口提供的字段不完全相同，例如指数日线接口没有换手率。百分比字段保留数据源的百分点值（`1.2` 表示 `1.2%`）；A 股 ETF/股票成交量沿用源接口的手数，港美股为股，指数沿用其源单位。不用实时 PE/PB、市值或资金流冒充历史每日快照。

### 请求与更新规则

- 已覆盖区间直接读本地；扩大区间只补缺口，不按每次回测复制整段历史。
- 成功查询的空区间也记录覆盖，避免周末/假日反复请求。最近七天内不完整或空响应缓存 24 小时，之后允许再查，避免源站发布延迟造成永久缺口。
- 股票/ETF 的前、后复权增量查询额外读取一个已缓存交易日作为校验。若历史价格发生变化，完整重建该序列已有区间，防止拼接不同复权口径。数据缺失时回滚，保留旧缓存。
- 按对应市场时区（上海、香港或纽约），当地 18:00 后才纳入当天日线；周末退到周五，节假日由源响应决定。首页显示**实际缓存日期**，与同步目标区分。
- SQLite 写事务合并同库的并发源请求；失败保留数据并冷却 30 秒。常规源异常最多额外重试一次。首页自动同步结果复用 30 秒，手动同步绕过界面结果缓存，仍遵守数据缓存和失败冷却。
- 自动同步发生在进入/操作工作台时，不在关闭应用后后台运行。历史行不会每日过期或自动清除；自选滚动五年是默认加载范围，研究更早区间时可扩展。
- 数据管理分别展示日线增量库与旧版研究快照；旧缓存清理按钮只作用于 DuckDB / 旧文件。

详情与验证记录见 [日线分支说明](docs/daily-mode.md)。


### 港股 / 美股（当前重点）

自选支持 `AAPL`、`MSFT`、`NVDA`、`SPY` 等美股代码，以及 `00700.HK`、`09988.HK` 等港股代码。`700.HK`、`HK00700`、`00700` 会统一成 `00700.HK`，`BRK.B` 会统一成 `BRK-B`，避免重复缓存。新建自选默认给出港美股示例；已有列表保留，通过“＋”搜索添加其他标的。

`global_daily` 是默认行情入口：港美股使用 Yahoo / yfinance，A 股继续使用 AKShare。旧 `akshare` 配置名仍接受，并通过相同入口路由。两类数据源复用同一个增量缓存。

- 港股按香港、美股按纽约时区判断已完成日线，当地 18:00 后纳入当天数据；纽约夏令时自动处理。不拉盘前、盘后或分钟行情。
- 保存 OHLCV、调整后收盘价、分红、拆股，以及源数据提供的资本利得。qfq 额外保留源 OHLC，币种和成交量单位也持久保存。
- Yahoo 的 qfq 是分红与拆股调整；none 仍是 Yahoo 的拆股调整口径，不代表交易当时完全原始的未复权报价。不支持 hfq。所有这些字段保持来源口径，未提供的成交额和换手率不估算。
- 港美股成交量单位为股，货币以接口实际返回为准，不能将 HKD 与 USD 的价格直接比较。回测默认选美股，可切换港股/A股；跨币种组合会明确拒绝，尚不提供历史 FX 组合换算。
- 当前港美股回测是单币种、指定佣金的研究模式，未实现当地完整税费、港股 board lot 和清算约束，不应用 A 股真实交易约束。港美股日终模拟交易暂未开放。
- 网络失败冷却 **30 秒**，从失败发生时计时；首页结果缓存也是 30 秒，手动同步仍遵守失败冷却。不会自动以每 30 秒频率轮询。


### macOS 应用图标

本机已安装 `/Applications/Kairos.app`。在 Finder 的“应用程序”中双击 Kairos，或通过 Spotlight 搜索 Kairos，即可自动启动本地服务并打开默认浏览器，无需终端。服务已经运行时会复用；关闭浏览器不会停止后台服务。重启 Mac 后再次点击图标即可，不会开机自动启动。

启动器依赖当前项目目录及其 `.venv`，不是独立打包 Python 的发行版。若移动项目，需重新构建启动器：

```bash
bash scripts/build_macos_app.sh
```

构建使用 Xcode Command Line Tools 和项目 Python 环境，生成 `dist/Kairos.app`（本机架构、本地签名）；将它放入“应用程序”即可。日志位于 `logs/launcher.log`。启动器会检查项目路径、现有监听进程的目录及 Streamlit 健康状态，端口被其他项目占用时显示提示。原 `start.command` 仍可使用。


### 工作台与设置

工作台只展示自选列表、所选股票的日线行情和图表，保留简短的行情日期与更新提示。右上角“设置”集中管理自动更新偏好、同步详情、缓存占用、数据源与复权说明、完整日线导出、原有数据工具及日志/系统功能。移除自选不会清除历史缓存。

添加自选时点击“＋”，输入名称或代码后搜索，再点击结果中的“添加”；已有标的显示“已添加”。支持常用港美股中文名称，其他标的可通过英文名称或代码查询，搜索结果限平台支持的港股、美股和 A 股股票/ETF。搜索仅在提交时发起，结果与失败复用 30 秒，不下载行情历史；实际添加后才同步日线。

### 大盘、估值与可保存的画线

顶部提供纳斯达克综合指数、QQQ、SPY、恒生及恒生科技入口，点击可切换日／周线。五个标的与自选一样缓存五年。恒生科技来自新浪真实指数，其他大盘来自 Yahoo；新浪历史接口仅支持整段返回，缓存缺口触发后只保存需要的日期。指数按点位展示，不按股票实盘交易。

工作台展示最新市盈率 TTM、预期市盈率、市净率、市值和股息率，附获取时间。估值缓存 24 小时，失败冷却 30 秒；缺失显示 `—`，不将最新估值伪装成历史每日数据。完整资料可在设置查看。成交量副图提供 5/20 周期均线，切换周线后按周计算。

自选“排序与置顶”可选择股票、置顶/取消置顶，并在同组内上移或下移；排序和置顶重启后保留。当前用户列表在原七只上加入 BE、GLW、MU、NVO、TSM、INTC、V（Visa）、BAC、TSLA、META、03690.HK（美团）、01810.HK（小米），不覆盖其他已有自选。

在图表工具栏选择水平线或趋势线后点击绘制，可填写名称、标记“重要”。每次画线自动保存，图下“管理辅助线”可以改名称、价格、端点、颜色、重要标记或删除。日／周线共享同一标的的辅助线，页面刷新和应用重启后仍在。线的价格按当前图表复权口径保存，未来公司行动导致复权基准变化时应核对；周趋势线端点映射到对应周，超出缓存或两个端点落在同周时不绘制该趋势线。

图表使用 Apache-2.0 开源的 TradingView Lightweight Charts 5.2.1，图内 Logo 已关闭；完整署名及链接保留在“设置 → 日志与系统 → 开源组件”，随项目附带 LICENSE/NOTICE。

### Agent 画线接口

在项目目录执行：

```bash
.venv/bin/python -m src.agent.chart help
.venv/bin/python -m src.agent.chart symbols
.venv/bin/python -m src.agent.chart bars --symbol AAPL --interval 1wk --tail 30
.venv/bin/python -m src.agent.chart list --symbol AAPL
```

`ChartAgent` 的 Python API 和命令行可读取缓存、创建/修改水平线与趋势线、按 ID 删除；不访问行情网络，也不连接券商或下单。页面和 Agent 按单条 ID 修改，避免用整个集合覆盖其他人的线。外部 Agent 改完后刷新页面即可看到。完整示例、价格口径与边界见 `help()` 和 [Kairos 画线 Skill](skills/kairos-chart/SKILL.md)；设置中也可查看帮助并下载 Skill。本机已通过链接安装到 Codex skills 目录，后续 Agent 可发现它。
