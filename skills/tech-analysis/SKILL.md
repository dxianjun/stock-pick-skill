---
name: stock-tech-analysis
description: A 股技术分析 skill。支持大盘指数分析及明日推演、板块日线 MACD 底背离检测、周线下跌趋势+30%%跌幅筛选。基于东方财富行情 API，无需 API Key。
version: 1.0.0
metadata: {"openclaw": {"requires": {"bins": ["python3"], "env": []}, "primaryEnv": "", "emoji": "📉", "install": [{"id": "pip-tech", "kind": "command", "command": "pip3 install requests>=2.28.0 pandas>=2.0.0", "bins": ["python3"], "label": "安装技术分析依赖 (requests pandas)"}]}}
---

# A 股技术分析 Skill (stock-tech-analysis)

提供三大技术分析能力，数据源为东方财富行情 API，免费直连无需代理。

## Agent 执行规则

1. 首次使用前检查依赖：运行 `pip3 install requests pandas`，若已安装则跳过。
2. 脚本位于 `{baseDir}/scripts/tech_analysis.py`（项目结构中为 `skills/financial-data/scripts/tech_analysis.py`）。
3. `{baseDir}` 指向本 skill 所在目录。脚本实际路径为 `{baseDir}/scripts/tech_analysis.py`。

> **注意**：`tech_analysis.py` 位于 `skills/financial-data/scripts/` 目录下（与 `stock-pick-data` 共享 scripts 目录）。如果你通过独立 skill 目录安装，请确认脚本路径正确。

## CLI 用法

### 1. 大盘指数分析及明日推演

分析上证指数、深证成指、创业板指的均线系统、MACD、量能，并给出明日推演（偏多/偏空/震荡）。

```bash
# 表格输出
python {baseDir}/scripts/tech_analysis.py market-index

# JSON 输出
python {baseDir}/scripts/tech_analysis.py market-index --format json
```

输出内容：
- 当前指数点位
- MA5 / MA10 / MA20 / MA60 均线位
- 量比及量能信号（放量/缩量）
- 支撑位 / 压力位
- MACD 指标（DIF / DEA / 柱状图）
- **明日推演**：偏多/偏空/震荡 + 详细理由

### 2. 板块日线 MACD 底背离检测

扫描全市场约 90 个行业板块，检测板块内个股是否出现日线 MACD 底背离信号（近 60 日窗口）。

```bash
# 默认扫描
python {baseDir}/scripts/tech_analysis.py sector-macd

# JSON 输出
python {baseDir}/scripts/tech_analysis.py sector-macd --format json
```

底背离判定逻辑：
- 价格创出新低（后低点 < 前低点）
- MACD 柱状图未创新低（后低点 > 前低点）
- 检查所有低点对（含边界点），提高检测灵敏度

输出：按板块分组，列出各板块中出现底背离的个股清单。

### 3. 周线下跌趋势 + 30% 跌幅筛选

扫描全市场 A 股（按市值降序），筛选周线处于下跌趋势且从高点跌幅超过 30% 的股票。

```bash
# 默认筛选（市值 > 50 亿）
python {baseDir}/scripts/tech_analysis.py weekly-downtrend

# 自定义市值下限
python {baseDir}/scripts/tech_analysis.py weekly-downtrend --market-cap-min 100

# JSON 输出
python {baseDir}/scripts/tech_analysis.py weekly-downtrend --format json
```

筛选条件：
- 周线收盘价呈下跌趋势（MA5 < MA10 < MA20）
- 从近 1 年最高点跌幅 >= 30%
- 市值 >= 设定下限（默认 50 亿）

输出字段：股票名称、代码、当前价、高点价、跌幅(%)、市值(亿)。

## 注意事项

- 东方财富 API 偶发不稳定，脚本内置 3 次重试 + 退避机制。
- `sector-macd` 和 `weekly-downtrend` 涉及大量 API 调用（并发 10 线程），执行时间约 1-3 分钟。
- 需要中国大陆网络环境。

## 依赖

- Python 3.10+
- requests >= 2.28.0
- pandas >= 2.0.0

## 数据源

| 数据类型 | 来源 | 说明 |
|---------|------|------|
| K 线数据（日/周线） | 东方财富 push2his API | 免费直连 |
| 板块成分股 | 东方财富 push2 API | 免费直连 |
| 排名数据 | 新浪财经排名 API | 免费直连 |
