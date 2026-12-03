# 个人量化工作区

双击 **启动量化网页.command**，服务会启动并打开默认浏览器。重复打开会复用同一工作区已启动的服务，按 Ctrl+C 可停止服务。也可在项目目录运行 `/Users/freedom/miniforge3/envs/myroot/bin/python web_platform.py --open`，优先使用 http://127.0.0.1:8765/ 。端口被占用时会在 8765–8784 中自动选择可用端口。如需固定端口可追加 `--port 8766`。仅预览行情可直接打开 [静态网页](docs/index.html)。首次使用见 [上手手册](QUICKSTART.md)，功能细节见 [网页指南](WEB-README.md)。

## 项目定位

QUANT 是供你和朋友长期使用的个人投资工作台，覆盖行情管理、研究复现、委托交接和交易记录核对。平台先打通日常流程，策略后续独立研究。现有 ETF 样例用于检验数据、回测和模拟执行。

现阶段按各自电脑和账户独立运行设计。你们可共用代码，也可主动交换可分享的研究笔记与结果。行情导入、研究运行、模拟账本和 IBKR 委托记录保存在各自的工作区。同一工作区只有一套本地记录，因此共用一台电脑时，各自使用独立的系统用户和工作区。模拟交易时，先在 TWS 确认当前为 Paper 会话，再用 BasketTrader 导入 CSV，核对账户、合约、方向、数量和限价后自行发送。

[![QUANT 架构流程图，展示研究回测、委托演练、人工确认和暂未实现的功能](docs/quant-architecture.png)](docs/quant-architecture.png)

## 共用代码与个人资料

GitHub 用于管理共用代码和发布下载包。每个人在自己的电脑安装同一版本，启动程序会显示实际个人资料目录。本机工作台只监听回环地址。

|目录|内容|
|---|---|
|`data/`|行情、模拟账户 SQLite 文件和 IBKR 委托文件 |
|`projects/`|个人研究笔记、数据配置和运行记录 |
|`reports/`|模拟交易与核对报告 |

这些目录相对于个人资料目录。旧版工作区仍使用原有位置。全新安装默认使用 `~/QUANT-Workspace`。如需让另一份代码打开原有工作区，可在启动前设置 `QUANT_WORKSPACE_DIR` 指向该目录。切换代码版本时，先在原启动终端按 Ctrl+C 停止本地服务，再启动新版本。备份个人资料时，先停止服务，再复制上述目录到仅本人可访问的位置。

|日常操作|位置或产物|
|---|---|
|选择数据|工作台显示快照日期、品种和交易日数|
|新建研究|每个项目保留独立笔记及输入数据校验值|
|运行并回看|projects/项目名/runs 内按 UTC 时间保存源笔记、输出、数据配置和成功或失败状态|
|核对模拟记录|reports 下查看委托、每日账户及对账输出|

终端入口为 `/Users/freedom/miniforge3/envs/myroot/bin/python workbench.py`，子命令包括 datasets、import-csv、new 和 run。历史行情以美元复权收盘价提供。

## 工作区入口

在本目录运行以下命令。金额仅用于本地模拟。paper 会从输出的委托记录重建每日现金、持仓和市值，逐日与账户账本核对，发现差异即报错。

```bash
/Users/freedom/miniforge3/envs/myroot/bin/python quant.py research
/Users/freedom/miniforge3/envs/myroot/bin/python quant.py paper --capital 10000
/Users/freedom/miniforge3/envs/myroot/bin/python quant.py refresh 2026-11-24
```

## 运行与复核

在本目录运行 `/Users/freedom/miniforge3/envs/myroot/bin/python research.py`。加上 `--cost-bps 20` 可以复算较高成本情景。报告保存在 reports，每日记录日期、复权收盘价、收盘后仓位、仓位变化、净值和相对历史高点的回撤。相同参数重新运行会更新对应报告。

行情快照覆盖 2018 至 2025 年。SPY 使用 Yahoo Finance 的美元复权日收盘价，以分红再投资口径估算收益。用 FRED 标普 500 指数的非空日期独立核对交易日。两个文件一同冻结，便于复算。[SPY 数据源](https://query1.finance.yahoo.com/v8/finance/chart/SPY?period1=1514764800&period2=1767225600&interval=1d) · [交易日核对来源](https://fred.stlouisfed.org/series/SP500)

## 第一项研究

检验月度趋势过滤能否以可接受的收益代价降低最大回撤。每月第一个交易日，若前一交易日收盘价高于截至当日的 200 日均价，则在本交易日收盘切换到 100% SPY，否则切换到现金。新仓位从下一段收盘到收盘的收益开始生效。基准在同一天买入并持有。每次全仓买卖从净值扣除 5 个基点，期末按持仓市值计价。假设现金利息和税费为零、可投资任意份额。收盘成交价、个人税后收益和实际佣金仍待模拟及实盘核对。

2018 年用于预热，2019 年开始完整回放。另从 2023 年初以空仓独立重启，检查起点依赖。后一区间包含在全期内，仅作分段检验。后续若根据这些结果修改规则，需登记版本，并保留新的未观察区间作前瞻验证。

## 从研究到交易

|阶段|交付和验收|
|---|---|
|公开行情研究（已搭建）|从固定数据、固定规则生成逐日净值和买卖记录，同期对比基准并改变交易成本。|
|个人组合设计|确认基础币种、闲置资金期限和可承受亏损。加入现金利息、换汇及适用税费，检查不同起点、市场下跌与横盘区间，预先登记下一轮验证条件。|
|IBKR 模拟接入|获得明确许可后在本机连接 Paper 会话，先只读核对合约、币种及行情时间，再按批准的模拟资金把目标仓位换算为股数。留存委托、部分成交、撤单、费用和持仓，每日与券商对账。断线恢复先查未结订单以免重复提交。|
|小额实盘|资金、风险上限及订单权限明确后，先预览交易金额、限价和剩余现金。单独确认真实订单后执行。出现过期行情、超限或对账差异时停止新增委托，保留人工干预。|
|持续运营|按月归因收益、回撤、持仓暴露与执行偏差。根据预先约定的资本和风险预算决定是否扩大规模。|

IBKR 模拟成交使用盘口最优档，实际流动性与成交效果需独立核验。[IBKR 模拟账户说明](https://www.interactivebrokers.com/support/faq/content/limitations-paper-trading-account-35807733)

## 股票敞口与短债对照

运行 `/Users/freedom/miniforge3/envs/myroot/bin/python portfolio.py`，读取 SPY 和 BIL 的美元复权收盘价，用短期国债 ETF 承接防守仓位。2019–2022 年趋势策略平均股票仓位用于确定固定组合的目标比例。2023–2025 年从单位现金净值独立启动，比较趋势切换、按月恢复固定比例、事后匹配仓位与全持 SPY。每次买入和卖出分别按交易金额收取 5 个基点，月内权重随价格漂移。BIL 的收益是 ETF 持有回报，实际账户现金利息应另行核算。事后匹配使用评价期平均股票权重，仅供收益归因。

每日费用以初始净值为单位，结果保存至 reports/portfolio-*.csv。固定比例来自较早时期，整个分析为历史回看。资料为冻结快照，更新行情时需要同步核对交易日和公司行动。[BIL 行情来源](https://query1.finance.yahoo.com/v8/finance/chart/BIL?period1=1514764800&period2=1767225600&interval=1d)

## 整股执行演练

运行 `/Users/freedom/miniforge3/envs/myroot/bin/python paper.py --capital 10000`。参数是离线模拟美元本金。程序按月使用上一交易日的信息确定目标和整股数量，以当日公开收盘价模拟成交，先卖后买，每边计入 5 个基点费用。预算不足的买单整笔拒绝并记账，下一个月重新计算。每笔委托留存信号日期、方向、数量、收盘参考价、处理结果和现金余额。每日账本保存现金、两种 ETF 的持股数与收盘市值。不同本金生成独立文件，同一本金可重复回放。

本演练假设卖出所得可即时使用，并以未复权收盘价计价，省略股息入账、税费、实际券商结算和盘口滑点。账本用于检验下单及现金流逻辑。含股息再投资的历史表现见 portfolio.py 报告。

## 追加区间复核

运行 `/Users/freedom/miniforge3/envs/myroot/bin/python refresh.py 2026-11-24`，末尾参数可换为已结束的日期。使用 2025 年行情预热，自 2026 年首个交易日以单位本金独立启动。沿用月度趋势、固定配置（SPY 目标 70.8333%）和持有 SPY 三条规则及单边 5 基点费用。每次成功更新保存至 data/snapshots 的独立目录。summary.json 含请求日期、实际首末日期、交易日数、输入来源与校验值。以实际末日为准。新快照以 Yahoo Finance 同源的标普指数核对两只 ETF 的交易日，共同缺失的交易日仍可能漏检。此流程为历史追加区间评估。

### 拒单后的等待时间

在 `quant.py paper --capital 100000` 后加 `--retry-next` 可比较两种处理方式。此选项让月初因现金不足而被拒的买单在下一交易日按前收盘价重算整股数，仍以模拟成交时的可用现金判定是否成交。再次拒单后等待下个月。两组账本分别保存，带此选项的文件名含 retry。

以 2023–2025 年和 10 万美元假设本金回放，默认规则有 59 个收盘时全现金的交易日，次日重算一次有 40 个。现金偏离减少的幅度取决于成交时的价格。此处的拒单机制为本地模拟假设。

## 风险预算比较

运行 `/Users/freedom/miniforge3/envs/myroot/bin/python quant.py risk`，查看 2018–2025 年五种固定股票权重的累计税前美元收益与最深回撤。其余仓位投向 BIL，按月再平衡，沿用复权日收盘价、可交易碎股和单边 5 基点的假设。reports/risk.csv 列出该次回撤的峰值日、谷底日和首次收盘恢复前高的日期。历时按峰值到恢复的自然日计算。恢复日期为空表示截至样本结束仍低于前高。盘中波动和个人税负会改变实际体验，历史回撤无法约束未来亏损。

将指定的公开行情快照用于整股演练，可运行 `/Users/freedom/miniforge3/envs/myroot/bin/python quant.py paper --snapshot 2026-11-24-35b515c7cbb4 --capital 10000`。程序验证快照清单及行情文件的校验值，从 2026 年首个交易日以模拟本金独立启动，委托与逐日账户保存到 reports 下的同名快照目录。历史冻结样本仍通过省略 --snapshot 运行。

### 核对整股持仓的应得分红

在项目目录运行以下命令，用 Yahoo Finance 的 SPY 和 BIL 分红事件快照核对 2026 年模拟账本。输入须覆盖相同交易日，期初为空仓。程序按除息前收盘股数计算税前应得额，在同一目录生成分红明细。该金额单列统计，未参与后续买单预算，实际付款日期、预扣税及再投资仍需另行核算。

```bash
/Users/freedom/miniforge3/envs/myroot/bin/python dividends.py reports/2026-11-24-35b515c7cbb4/offline-10000.00-account.csv data/events-20261124-SPY.json data/events-20261124-BIL.json
```

## 回归检查

开发、评审、模块契约及策略评价见 [QUANT 工程指南](ENGINEERING.md)。在项目目录运行 `/Users/freedom/miniforge3/envs/myroot/bin/python tools/check.py` 执行静态检查、默认离线测试和 Benchmark。默认测试使用合成数据和临时账本。复算既有历史结果时，按工程指南设置 `QUANT_WORKSPACE_DIR` 并运行 `historical_checks.py`。

整股固定配置对照可在同一条 `quant.py paper` 命令后添加 `--fixed`。每月用前一交易日收盘市值计算 SPY 17/24、BIL 7/24 的目标整股数，预留估算买卖费用后分别向下取整，先卖后买。该模式采用每月一次的执行频率。文件名含 fixed；将对应账户文件传给 dividends.py 即可复算税前应得分红。

## IBKR 合约核对

运行 `/Users/freedom/miniforge3/envs/myroot/bin/python contracts.py` 可生成 SPY、BIL 的合约查询字段。预期主挂牌市场为 ARCA，路由为 SMART。后续接入 TWS 时，按请求收集 contractDetails 回传的 contract 字段，收到同一请求的 contractDetailsEnd 后才标记完成。离线核对输入格式按代码分组，例如每组为 `{"complete": true, "contracts": [...]}`，每个候选合约需包含查询字段和整数 conId。用 `contracts.py --responses 文件路径` 核对，输出唯一匹配的合约编号。合约查询字段和本地测试用编号均不能代替券商回传。[IBKR 合约详情说明](https://www.interactivebrokers.com/docs/tws-api/doc/contracts/details)

### 本机合约查询入口

ibkr_contracts.py 使用官方同步 TWS Python API（10.40 起）查询合约详情。获得连接许可并确认 TWS 显示 Paper 模式后，再用 `--paper-port` 指定该会话设置中的端口。端口号本身不能鉴别账户模式。程序向本机请求 SPY 和 BIL 的合约详情，核对后显示编号并断开。本工作区的公开行情研究可以独立运行。当前接口测试使用模拟回传；实际会话握手和券商合约编号仍待核对。[IBKR 同步接口说明](https://www.interactivebrokers.com/docs/tws-api/sync-doc/introduction)

### 导入自己的日线

在工作台的“研究项目”选择 UTF-8 CSV 并点击“校验并导入”，或运行 `/Users/freedom/miniforge3/envs/myroot/bin/python workbench.py import-csv 文件路径`。列名为 date、symbol、adjusted_close。每行表示一个交易日一个品种的美元复权收盘价，日期格式为 YYYY-MM-DD。平台按输入的币种及复权口径使用数据，导入前请向数据源确认。每个文件按内容生成独立编号，相同文件复用同一份存档。不同品种的日期按并集合并，缺失价格保留为空值。导入结果会显示缺失格数；该值只基于文件内已有日期，无法识别所有品种共同遗漏的交易日。导入数据属于研究项目输入，已有交易演练使用其各自的冻结数据源。

### 在网页核对模拟账本

在「历史演练」页可使用 SPY/BIL 冻结快照回放历史行情。展开「模拟账户对账」，选择本地账本，再点击「核对持仓与委托」。对账通过后可查看现金、持股、收盘市值和委托记录，也可勾选「只看拒单」。

