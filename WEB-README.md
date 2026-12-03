# QUANT 网页工作台

QUANT 面向长期个人投资。你和朋友可以使用同一版本的代码，各自在本机管理研究、历史演练和 IBKR 委托文件。每个工作区有自己的账本和委托记录。共享研究成果时，可从运行历史下载选定的笔记或 CSV。交易账户和发单操作在各自的 TWS 会话中核对。

双击 docs/index.html 可直接检查本地 UTF-8 日线 CSV、试用合成数据、下载检查摘要。支持 UTF-8 BOM、带双引号的字段和 CRLF 换行。列顺序可调整。输入包含三列 date,symbol,adjusted_close，日期格式 YYYY-MM-DD，价格单位为美元。缺失格以文件内日期与品种并集计算。

## 本地运行项目

使用 Python 3.11 或以上的独立环境安装 requirements-web.txt。网页归档运行自动使用启动服务的同一 Python 解释器，运行记录保留解释器路径与版本。用该环境的解释器运行 `web_platform.py --open`，会自动打开终端显示的本机网址。默认优先使用 8765，若被占用会尝试 8766–8784。重复启动会优先复用该范围内同一工作区的服务。追加 `--port 8766` 可固定端口。服务重启后可点击网页的「重新连接」。上传行情并点击“存入本机研究项目”，创建项目，按“运行代码”即可看到输出。项目笔记可自行编辑。只运行自己信任的项目。终端 Ctrl+C 停止服务。公开下载包只包含网页、服务和项目所需源码；下载者从自己的 CSV 或合成示例开始。

## 各自在本机使用同一版本

两人可以从同一个 GitHub 提交或下载包安装代码。新安装的个人资料默认存入 `~/QUANT-Workspace`，终端会显示实际位置，网页会显示目录名。代码升级时，关闭原有服务再启动新版本，继续使用同一资料目录。若原安装已在代码目录下保存 `data/`、`projects/` 或 `reports/`，启动时仍从原位置读取。也可设置环境变量 `QUANT_WORKSPACE_DIR`，将新版代码指向保留的资料目录。

Git 忽略工作区内的行情、研究项目、报告和本地配置。公开下载包按文件清单构建，覆盖程序与使用说明。各自的资料应通过个人备份保留。共享研究时，可在网页导出需要分享的笔记或 CSV，再自行检查内容。

## GitHub Pages

运行 public_release.py 可生成 release/quant-pages.zip。将该包解压到目标仓库根目录，推送到 GitHub 后在 Pages 设置里选择部署分支与 /docs 目录。包内包含页面引用的下载文件，支持仓库子路径访问。

运行 web_platform.py --package-only 可重新生成 docs/quant-workspace.zip。将 docs 内四个文件作为公开静态站点发布，或在仓库 Settings → Pages 选择分支的 /docs 目录。发布后任何访客均可在浏览器使用行情检查和下载。Pages 提供静态托管，本机接口仅在下载者自己启动服务后生效。请只将准备公开的内容加入公开仓库。

本机页面的「运行历史」按所选项目列出以 UTC 标记的归档。可查看运行状态、文本输出和下载带结果的 .ipynb 文件。今后的失败运行会保存异常摘要；旧记录可能只有状态。个人归档只由本机服务读取。

在本机页面展开「编辑分析代码」，载入所选项目，输入使用 prices 行情表的 Python 代码并保存，再点击「运行代码」。网页维护一个独立的分析单元。其他笔记单元原样保留。若另一窗口已修改笔记，页面会提示重新载入并保留当前草稿。

行情检查成功后可展开「复权收盘价走势」，选择一个品种。横轴按日历日期排列。若该品种缺少文件内其他品种已有的日期，折线在该处断开；只有一个观测时显示为点。价格范围与缺失数也用文字列出。图表只读取本次在浏览器中载入的文件。

本机工作区中可展开「模拟账户对账」，选择已有的 SPY/BIL 离线账本并逐日核对。核对通过后显示现金、股数、未含分红的市值和委托状态。下载包初次运行会显示空账本状态；此功能依赖工作区原有的配对账本和对应行情。

顶部导航按行情数据、研究项目、历史演练和 IBKR 委托分区。可分别收藏 #data、#research、#simulation、#orders 链接。导航切换保留本次页面中的上传预览、选择和代码草稿；刷新前请先保存代码。从行情页点击「存入本机研究项目」，保存成功后将切换到已选中该数据集的研究页。

本机行情页可选择已保存的数据集并点击「查看数据」，预览日期、缺失值和价格走势。点击「选入研究项目」会选择原数据集，项目继续使用它已有的版本和数据指纹。

选择已有项目时，研究页会显示它绑定的数据集和最近一次归档的时间与状态。点击「查看项目行情」可回到行情页核对该数据。新建项目的下拉框用于选择新项目的数据。

「历史演练」页的「历史整股演练」可选择已有的 SPY/BIL 版本化行情、假设本金和样例。每次执行先生成并核对账本，通过后单独保存到 reports/replays。演练只使用支持整股执行的冻结行情，导入的复权 CSV 用于研究。

历史账本通过核对后，页面显示区间累计收益和最大回撤，并可下载逐日账户与委托 CSV。收益以初始模拟现金为基准，回撤同时考虑期初现金和后续各日收盘市值的高点。统计使用不含分红的价格口径。

在「运行历史」中选择记录，可点击「复跑该归档」。工作台校验源笔记与行情指纹，并将复跑结果另存，记录来源运行编号。笔记仍在当前项目目录和 Python 环境执行，因此外部文件、库版本和随机状态需要自行固定。

历史演练通过对账后，可展开「账户市值与回撤走势」切换两个指标。回撤逐日沿用净值摘要的同一口径，摘要标注最大回撤的谷底日期。

### 在研究项目中回测自定义仓位

在「编辑分析代码」中可导入 `from backtest import backtest`，然后调用 `backtest(prices, targets, capital=10000, cost_bps=5)`。已有的 `prices` 是美元复权收盘价表。自行构造 `targets`，其行索引是发出信号的交易日，列为参与回测的品种。例如，检查框架时可使用合成的恒定 50% 仓位和一列行情。

```python
from backtest import backtest
sample = prices.iloc[:, :1].dropna()
targets = sample.iloc[:1].copy()
targets.iloc[:, :] = 0.5
ledger = backtest(sample, targets, capital=10000, cost_bps=5)
print(ledger.tail())
```

每条信号在行情表的下一交易日收盘执行。在两个信号之间持仓随价格变化。日期需按升序排列，参与回测的品种须提供完整、对齐的价格。采用只做多、允许碎股、剩余仓位持有零息现金的假设，并按成交金额收取单边费用。输出含信号日期、净值、现金、成交金额、费用和回撤。样本最后一日的信号无法在样本内成交，可从 `ledger.attrs["pending_signal"]` 确认。调用者负责保证信号计算只使用当时可得的数据。

要保留逐日回测账本，在分析代码末尾添加 `from workbench import save_run_csv` 和 `save_run_csv(ledger, "backtest.csv")`。运行后，在「运行历史」点选该次记录并下载 CSV。报告跟随本次运行归档，复跑也会生成独立副本。

运行历史里的「预览回测曲线」可以读取已归档的逐日回测表，并切换净值和回撤。支持第一列是升序交易日、另含 nav 和 drawdown 的 CSV。nav 采用美元净值，drawdown 采用小数比例。其余归档表格可正常下载。

### 生成整股委托草案

研究笔记可将自己选定的目标权重和假设账户余额换算为整股草案。使用未复权的手填美元参考价，每个持仓或目标品种都需要覆盖。以下用合成品种演示。

```python
import pandas as pd
from order_plan import plan_orders
from workbench import save_run_csv

plan = plan_orders(
    cash_usd="100.00",
    holdings={"AAA": 10},
    prices_usd={"AAA": "100.00", "BBB": "50.00"},
    weights={"AAA": "0.25", "BBB": "0.50"},
)
print(plan["holdings"], plan["projected_cash_cents"])
if plan["orders"]:
    save_run_csv(pd.DataFrame(plan["orders"]), "order-draft.csv")
```

股数按调仓前市值向下取整。先卖出，再按品种代码顺序买入。买单受费用和目标现金预留约束，预计余额可能高于预留值，也可能因卖出费用而略低于预留值。结果同时列出目标股数和预计落地股数，金额以整数美分表示。草案只计算参考价情景，券商实际可用资金、费用、成交和结算需另行核对。

### IBKR 下单辅助

在本地工作台打开「IBKR 委托」，填写美元股票或 ETF 的代码、主上市交易所、方向、整股数量与限价，下载单笔 BasketTrader CSV。文件使用当日有效限价单和常规交易时段，账户由你在 TWS 中选择。模拟交易时，先在 TWS 确认当前为 Paper 会话，再用 BasketTrader 导入 CSV，核对账户、合约、方向、数量和限价后自行发送。平台目前通过文件交接，导入和券商回报需在 TWS 中核验。[IBKR 导入说明](https://ibkrguides.com/tws/usersguidebook/specializedorderentry/upload_basket.htm)

生成的 IBKR 文件会在本机保存副本，并在 CSV 的 OrderRef 列写入参考号。展开「委托文件记录」可查看最近生成的文件并重新下载同一份。此记录反映文件生成时间，券商是否已接收或成交请在 TWS 核对。账户由你在 TWS 中选择。

在 TWS 核对后，可在「委托文件记录」点击「记录回报」，填写状态和累计成交整股数。每条手动回报保存在本地委托文件记录中，页面显示最后一次记录。撤销时可保留已经成交的股数。回报未与 IBKR 自动同步，当前支持整股状态，账户和成交均以 TWS 为准。

### 个人库每日更新（macOS）

登录当前 Mac 后，系统服务 `local.quant.market-daily` 每天香港时间 07:30 启动，每小时检查欠账。睡眠后唤醒、重新登录时按纽约已收盘交易日补齐。作业独立于 Codex 和网页。运行机当前时区应为香港；控制命令在 QUANT 项目目录运行：

```bash
/Users/freedom/miniforge3/envs/myroot/bin/python tools/market_agent.py status
/Users/freedom/miniforge3/envs/myroot/bin/python tools/market_agent.py run
/Users/freedom/miniforge3/envs/myroot/bin/python tools/market_agent.py pause
/Users/freedom/miniforge3/envs/myroot/bin/python tools/market_agent.py resume
```

本机自选 ETF 在个人数据目录 `data/us-equities/daily/etfs.txt` 中，每行一个交易所代码。默认 SPY、BIL；SPY 同时为质量检查提供参照交易日，始终同步。新增 ETF 首次补历史，其余 ETF 的既有归档可查询。状态和日志位于同目录；按日失败清单位于 `raw/daily/YYYY-MM-DD/failures.json`。各来源的限流等待独立记录，下一次系统触发时检查。运行中网页读取上次已发布版本，完成后重新查询即可见新数据。
