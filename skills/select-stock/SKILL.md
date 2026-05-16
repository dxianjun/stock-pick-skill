---
name: stock-pick
description: A 股智能选股 skill。支持自然语言选股条件（市盈率、市净率、ROE、涨跌幅等），行业板块成分股查询，个股行情查询，YAML 策略文件选股。基于 baostock + 东方财富 datacenter API 自建，无需 API Key。
version: 1.0.0
metadata: {"openclaw": {"requires": {"bins": ["python3"], "env": []}, "primaryEnv": "", "emoji": "📈", "install": [{"id": "pip-core", "kind": "command", "command": "pip3 install baostock>=0.8.8 pandas>=2.0.0 requests>=2.28.0 pyyaml>=6.0", "bins": ["python3"], "label": "安装选股核心依赖 (baostock pandas requests pyyaml)"}]}}
---

# A 股智能选股 Skill (stock-pick)

对标东方财富妙想 `mx_select_stock`，基于 baostock + 东方财富 datacenter API 自建，**无需 API Key**。

两阶段选股策略：
1. **Stage 1**: 东方财富 datacenter API 批量获取全市场财务数据（5510只/12页，秒级）
2. **Stage 2**: 对筛选后的少量股票用 baostock 逐个获取 PE/PB/行情

## Agent 执行规则

1. 首次使用前检查依赖：运行 `pip3 install baostock pandas requests pyyaml`，若已安装则跳过。
2. 所有命令基于 `{baseDir}/scripts/stock_screen.py`。
3. 默认由 Agent 直接执行命令，仅在需要用户确认筛选条件时暂停。
4. `{baseDir}` 指向本 skill 所在目录。策略文件位于 `{baseDir}/strategies/`。

## CLI 用法

### 1. 条件选股

```bash
# 自然语言选股（推荐）
python {baseDir}/scripts/stock_screen.py screen \
  --keyword "市盈率小于20且ROE大于15%"

# 精确参数选股
python {baseDir}/scripts/stock_screen.py screen \
  --pe-min 0 --pe-max 20 --pb-max 3 --roe-min 15 --limit 20

# 预设策略
python {baseDir}/scripts/stock_screen.py screen \
  --keyword "低估值高ROE小盘股"

# 输出 JSON / CSV
python {baseDir}/scripts/stock_screen.py screen \
  --pe-max 20 --format json --output-dir /tmp/stock_output
```

### 2. 板块成分股查询

```bash
# 行业板块
python {baseDir}/scripts/stock_screen.py board --industry "半导体"
```

> 注意：概念板块查询（`--concept`）暂不可用，需要代理网络。

### 3. 个股行情

```bash
python {baseDir}/scripts/stock_screen.py quote --codes 600519,000858
```

### 4. 用户自定义策略

```bash
# 使用预设策略文件（位于 {baseDir}/strategies/）
python {baseDir}/scripts/stock_screen.py strategy \
  --config {baseDir}/strategies/buffett_value.yaml

# 命令行覆盖策略参数
python {baseDir}/scripts/stock_screen.py strategy \
  --config {baseDir}/strategies/buffett_value.yaml --limit 10 --roe-min 25

# 使用自定义策略文件
python {baseDir}/scripts/stock_screen.py strategy \
  --config /path/to/my_strategy.yaml
```

策略文件格式（YAML）：

```yaml
name: 策略名称
description: 策略描述

conditions:
  pe_min: 0          # 市盈率最小值
  pe_max: 20         # 市盈率最大值
  pb_max: 3          # 市净率最大值
  roe_min: 15        # ROE最小值(%)
  market_cap_min: 100  # 市值最小值(亿元)

sort:
  by: 市盈率-动态
  order: asc

limit: 50
```

预设策略文件位于 `{baseDir}/strategies/`：
- `buffett_value.yaml` — 巴菲特价值投资
- `growth_high_roe.yaml` — 高成长小盘股
- `dividend_blue_chip.yaml` — 红利低波
- `custom_template.yaml` — 自定义策略模板（复制后修改）

## 支持的筛选条件

### 行情指标
| 条件 | 参数 | 示例 |
|------|------|------|
| 市盈率(动态) | `--pe-min`, `--pe-max` | `--pe-max 20` |
| 市净率 | `--pb-min`, `--pb-max` | `--pb-max 3` |
| 总市值(亿) | `--market-cap-min`, `--market-cap-max` | `--market-cap-max 200` |
| 最新价 | `--price-min`, `--price-max` | `--price-max 50` |
| 涨跌幅(%) | `--chg-min`, `--chg-max` | `--chg-min 2` |
| 换手率(%) | `--turnover-min` | `--turnover-min 3` |

### 财务指标
| 条件 | 参数 | 说明 |
|------|------|------|
| ROE(%) | `--roe-min` | 最新 ROE，需逐股查询财务数据 |

### 自然语言关键词
- 指标: 市盈率/PE、市净率/PB、市值、涨跌幅、换手率、股价、市销率/PS
- 运算: 大于/小于/在X到Y之间/不超过/超过
- 预设策略: 低估值、高ROE、小盘股、大盘蓝筹、低价股、涨停、跌停

### 排序与限制
| 参数 | 默认值 | 说明 |
|------|--------|------|
| `--sort-by` | 市盈率-动态 | 排序字段 |
| `--sort-order` | asc | asc/desc |
| `--limit` | 50 | 返回数量上限 |
| `--max-candidates` | 500 | 财务筛选后最大行情查询数 |
| `--format` | table | table/json/csv/all |
| `--output-dir` | scripts/output/ | 文件输出目录 |

## 返回数据格式

输出对标妙想 `mx_select_stock` 的 columns + dataList 格式：

```json
{
  "status": 0,
  "message": "ok",
  "data": {
    "resultType": 2000,
    "result": {
      "total": 15,
      "columns": [
        {"key": "代码", "title": "股票代码"},
        {"key": "名称", "title": "股票简称"},
        {"key": "最新价", "title": "最新价(元)", "unit": "元"},
        {"key": "涨跌幅", "title": "涨跌幅(%)", "unit": "%", "redGreenAble": true},
        {"key": "市盈率-动态", "title": "市盈率(动态)"},
        {"key": "市净率", "title": "市净率"},
        {"key": "总市值", "title": "总市值", "unit": "元"}
      ],
      "dataList": [
        {"代码": "600519", "名称": "贵州茅台", "最新价": 1680.0, "涨跌幅": 1.23, ...}
      ]
    }
  }
}
```

## 错误处理

- **数据为空**: 提示用户放宽条件，或建议到东方财富妙想 AI 选股。
- **网络超时**: 检查网络连接，baostock 需要直连上交所数据。
- **板块名称错误**: 提示用户使用 `query.py sectors` 查看可用板块列表。
- **baostock 版本过低**: 执行 `pip install -U baostock` 后重试。

## 依赖

- Python 3.10+
- baostock >= 0.8.8
- pandas >= 2.0.0
- requests >= 2.28.0
- pyyaml >= 6.0

## 数据源

| 数据类型 | 来源 | 说明 |
|---------|------|------|
| 财务数据（ROE/EPS/毛利率） | 东方财富 datacenter API | 直连可用，无需代理 |
| 行情/估值（PE/PB/价格） | baostock | 直连上交所数据，T+1 |
| 行业分类 | baostock | 证监会行业分类 |
