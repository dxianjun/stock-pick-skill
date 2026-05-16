---
name: stock-pick-data
description: A 股金融数据查询 skill。支持个股行情、财务分析指标（ROE/ROA/毛利率）、估值指标（PE/PB/PS/市值）、行业板块列表查询。基于 baostock + 东方财富 datacenter API，无需 API Key。
version: 1.0.0
metadata: {"openclaw": {"requires": {"bins": ["python3"], "env": []}, "primaryEnv": "", "emoji": "📊", "install": [{"id": "pip-core", "kind": "command", "command": "pip3 install baostock>=0.8.8 pandas>=2.0.0 requests>=2.28.0", "bins": ["python3"], "label": "安装数据查询依赖 (baostock pandas requests)"}]}}
---

# A 股金融数据查询 Skill (stock-pick-data)

基于 baostock + 东方财富 datacenter API 提供个股行情、财务指标、估值指标和板块列表查询能力。与 `stock-pick` 选股 skill 配合使用。

## Agent 执行规则

1. 首次使用前检查依赖：运行 `pip3 install baostock pandas requests`，若已安装则跳过。
2. 所有命令基于 `{baseDir}/scripts/` 目录。
3. `{baseDir}` 指向本 skill 所在目录（即 `skills/financial-data/`）。

## CLI 用法

### 个股行情

```bash
python {baseDir}/scripts/query.py quote --code 600519
```

### 个股财务分析指标（近 N 期）

```bash
# 默认近 4 期
python {baseDir}/scripts/query.py financial --code 600519 --periods 4
```

### 个股估值指标（PE/PB/PS/市值）

```bash
python {baseDir}/scripts/query.py valuation --code 600519
```

### 行业板块列表（支持搜索）

```bash
# 列出所有行业
python {baseDir}/scripts/query.py sectors --type industry

# 搜索特定行业
python {baseDir}/scripts/query.py sectors --type industry --search "银行"
```

> 注意：概念板块查询（`--type concept`）暂不可用（需要代理网络），请使用 `--type industry` 查询行业分类。

## 输出说明

- `quote`: 终端格式化输出，含最新价、涨跌幅、PE/PB、市值等
- `financial`: 表格输出，含 ROE、ROA、毛利率、净利率等完整财务指标
- `valuation`: 精简估值指标（PE/PB/PS + 市值）
- `sectors`: 板块列表，支持关键词搜索过滤

## 股票代码格式

支持以下格式：
- 6 位纯数字：`600519`、`000858`
- 带市场前缀：`sh600519`、`sz000858`

## 依赖

- Python 3.10+
- baostock >= 0.8.8
- pandas >= 2.0.0
- requests >= 2.28.0

## 数据源

| 数据类型 | 来源 | 说明 |
|---------|------|------|
| 财务数据（ROE/EPS/毛利率） | 东方财富 datacenter API | 直连可用，无需代理 |
| 行情/估值（PE/PB/价格） | baostock | 直连上交所数据，T+1 |
| 行业分类 | baostock | 证监会行业分类 |
