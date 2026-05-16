---
name: stock-realtime
description: A 股实时行情查询 skill。基于新浪财经 API 获取盘中实时股价、涨跌幅、成交量、成交额等数据，支持批量查询，无需 API Key。
version: 1.0.0
metadata: {"openclaw": {"requires": {"bins": ["python3"], "env": []}, "primaryEnv": "", "emoji": "💹", "install": [{"id": "pip-realtime", "kind": "command", "command": "pip3 install requests>=2.28.0", "bins": ["python3"], "label": "安装实时行情依赖 (requests)"}]}}
---

# A 股实时行情查询 Skill (stock-realtime)

基于新浪财经 `hq.sinajs.cn` 获取 A 股盘中实时行情。**仅依赖 requests**，最轻量。

与 `stock-pick-data`（T+1 数据）互补，本 skill 提供交易时段内的实时价格、涨跌幅、成交量等。

## Agent 执行规则

1. 首次使用前检查依赖：运行 `pip3 install requests`，若已安装则跳过。
2. 所有命令基于 `{baseDir}/scripts/sina_quote.py`。
3. 交易时段（9:30-11:30, 13:00-15:00）返回实时数据，非交易时段返回最近收盘价。

## CLI 用法

### 实时行情查询

```bash
# 单只股票（表格输出）
python {baseDir}/scripts/sina_quote.py quote --codes sh600519

# 多只股票（逗号分隔）
python {baseDir}/scripts/sina_quote.py quote --codes sh600519,sz000858,bj430047

# JSON 格式输出（适合程序调用）
python {baseDir}/scripts/sina_quote.py quote --codes sh600519 --format json

# 纯数字代码（自动识别市场）
python {baseDir}/scripts/sina_quote.py quote --codes 600519,000858
```

## 股票代码格式

| 格式 | 示例 | 说明 |
|------|------|------|
| 6 位纯数字 | `600519` | 自动识别市场（6xx→沪, 0xx/3xx→深, 8xx/4xx→京） |
| 带市场前缀 | `sh600519` | 沪市 |
| 带市场前缀 | `sz000858` | 深市 |
| 带市场前缀 | `bj430047` | 北交所 |

## 返回数据格式

```json
{
  "status": 0,
  "message": "ok",
  "data": {
    "resultType": 1000,
    "result": {
      "total": 1,
      "dataList": [
        {
          "代码": "600519",
          "名称": "贵州茅台",
          "今开": "1680.00",
          "昨收": "1685.00",
          "当前价": "1690.50",
          "最高价": "1695.00",
          "最低价": "1678.00",
          "涨跌额": 5.5,
          "涨跌幅": 0.33,
          "成交量(股)": "12345678",
          "成交额": "2087654321.00",
          "日期": "2026-04-30",
          "时间": "14:30:00",
          "状态": "00"
        }
      ]
    }
  }
}
```

## 注意事项

- 需要中国大陆网络环境访问新浪财经 API。
- 非交易时段返回的是最近一个交易日的收盘数据。
- 单次请求支持批量查询（逗号分隔代码）。

## 依赖

- Python 3.10+
- requests >= 2.28.0

## 数据源

| 数据类型 | 来源 | 说明 |
|---------|------|------|
| 实时行情 | 新浪财经 hq.sinajs.cn | 免费直连，需 Referer 头，GBK 编码 |
