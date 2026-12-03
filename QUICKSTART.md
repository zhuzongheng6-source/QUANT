# QUANT 使用手册

这份手册带你用合成数据跑通一次研究回测，再用已有的 SPY/BIL 冻结快照回放历史整股委托。研究回测可以在全新工作区完成，无需行情账号或 IBKR 连接。功能细节见 [网页指南](WEB-README.md)，两条流程见 [QUANT 架构图](docs/quant-architecture.png)。

## 1. 启动本机工作台

在项目根目录执行以下命令。第一行填你自己环境中的 Python 解释器绝对路径，要求 Python 3.11 或以上。下面使用本项目的本机路径作为示例。

```bash
QUANT_PYTHON=/Users/freedom/miniforge3/envs/myroot/bin/python
"$QUANT_PYTHON" -m pip install -r requirements-web.txt
"$QUANT_PYTHON" web_platform.py --open
```

浏览器会打开本地地址，通常是 `http://127.0.0.1:8765/`。如果端口被占用，以终端显示的地址为准。终端也会显示个人资料目录。首次安装通常使用 `~/QUANT-Workspace`，已有工作区会沿用本机配置。要单独保存本次练习，可在启动命令前设置，例如 `QUANT_WORKSPACE_DIR="$HOME/QUANT-Training" "$QUANT_PYTHON" web_platform.py --open`。

macOS 上已配置上述示例解释器的成员也可以双击 `启动量化网页.command`。在启动终端按 Ctrl+C 停止服务。

## 2. 跑一次研究回测

1. 在「行情数据」页点击「载入示例」，确认预览显示 3 条 `DEMO` 行情，再点击「存入本机研究项目」。也可以选择自己的 UTF-8 CSV，表头为 `date,symbol,adjusted_close`，价格为美元复权收盘价。
2. 在「研究项目」页选择刚存入的数据集，输入项目名，例如 `首次回测`，点击「创建项目」。在「已有项目」中选择该项目。
3. 展开「编辑分析代码」，点击「载入所选项目代码」。粘贴以下 Python 代码，点击「保存代码」，再点击「运行代码」。

   ```python
   from backtest import backtest
   from workbench import save_run_csv

   sample = prices[["DEMO"]]
   targets = sample.iloc[:1].copy()
   targets["DEMO"] = 0.5
   ledger = backtest(sample, targets, capital=10_000, cost_bps=5)
   save_run_csv(ledger, "first-backtest.csv")
   print(ledger[["nav", "cash", "fee", "drawdown"]])
   ```

4. 展开「运行历史」，选中最新成功归档，下载 `first-backtest.csv`。也可以在「预览回测曲线」中选中该表并点击「读取曲线」。使用内置示例时，应看到 3 条逐日记录，首日净值为 10,000 美元，第二个行情日收盘才按 50% 目标权重模拟成交。

代码使用内置品种 `DEMO`。如果换成自己的数据集，把两处 `DEMO` 改为实际品种，并保证所选行情完整。复跑时可使用「复跑该归档」生成独立记录。

## 3. 回放历史整股委托

1. 在「历史演练 → 历史整股演练」选择受支持的 SPY/BIL 冻结快照。全新工作区会显示缺少快照；上一步的 DEMO 复权 CSV 仅供研究回测。
2. 输入假设本金（例如 10000 美元），选择「固定配置」或「月度趋势」，点击「运行并核对账本」。
3. 查看自动展开的「模拟账户对账」。确认显示「对账通过」，核对期末现金、持股和市值。之后可重新选择该账本，或下载逐日账户和委托 CSV。

## 4. 可选的 IBKR 委托交接

需要交接委托时，在「IBKR 委托」填写实际品种、主上市交易所、方向、整股数量与限价，点击「下载 TWS 委托 CSV」。模拟交易时，先在 TWS 确认当前为 Paper 会话，再用 BasketTrader 导入 CSV，核对账户、合约、方向、数量和限价后自行发送。成交和状态以 TWS 为准，可按需将状态和累计成交股数手动回填到本地委托记录。

## 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 只有行情预览，无法创建研究项目 | 使用启动终端显示的本机地址。直接打开静态网页只能检查行情。 |
| 研究区没有可选数据集 | 回到行情页载入示例或选择 CSV，再点击「存入本机研究项目」。 |
| 归档里没有回测 CSV | 检查运行是否成功，以及分析代码是否执行了 `save_run_csv`。 |
| 历史整股演练没有快照 | 检查本机工作区是否已有受支持的 SPY/BIL 快照。普通复权 CSV 可用于研究回测。 |
