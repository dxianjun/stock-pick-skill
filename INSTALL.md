# A 股智能选股 (stock-pick) — 安装指南

## 环境要求

| 依赖 | 版本 | 说明 |
|------|------|------|
| Python | >= 3.10 | 使用了 `X \| Y` 联合类型语法 |
| 网络 | 中国大陆直连 | baostock 连接上交所、新浪/东方财富 API 均为国内服务 |

> 无需任何 API Key。所有数据源（baostock、东方财富、新浪财经）均为免费公开接口。

## 快速安装

```bash
# 1. 克隆项目
git clone <repo-url> stock-pick-skill
cd stock-pick-skill

# 2. 安装依赖
pip install -r requirements.txt
```

## 依赖说明

`requirements.txt` 包含全部依赖，按使用场景可分为三层：

| 层级 | 包 | 用途 | 必需 |
|------|------|------|------|
| 核心 CLI | `baostock` `pandas` `requests` | 选股、行情、数据查询 | 是 |
| YAML 策略 | `pyyaml` | 解析用户自定义策略文件 | 是 |
| Web API | `fastapi` `uvicorn` `pydantic` | REST API 服务 | 按需 |
| 定时调度 | `apscheduler` | 定时选股、盯盘提醒、复盘报告 | 按需 |
| 飞书推送 | `lark-oapi` | 飞书群聊卡片消息推送 | 按需 |

**最小安装**（仅使用 CLI 脚本）：

```bash
pip install baostock pandas requests pyyaml
```

## 使用方式

项目支持三种独立使用方式，互不依赖：

### 方式一：CLI 脚本（纯命令行）

直接运行 `skills/` 下的 Python 脚本，适合集成到自己的工具链或 cron 任务。

```bash
# 选股
python skills/select-stock/scripts/stock_screen.py screen \
  --keyword "市盈率小于20且ROE大于15%"

python skills/select-stock/scripts/stock_screen.py screen \
  --pe-max 20 --roe-min 15 --limit 20

# 策略选股（使用 YAML 策略文件）
python skills/select-stock/scripts/stock_screen.py strategy \
  --config adapters/user-strategies/buffett_value.yaml

# 行业板块成分股
python skills/select-stock/scripts/stock_screen.py board --industry "半导体"

# 个股行情
python skills/select-stock/scripts/stock_screen.py quote --codes 600519,000858

# 金融数据查询
python skills/financial-data/scripts/query.py quote --code 600519
python skills/financial-data/scripts/query.py financial --code 600519
python skills/financial-data/scripts/query.py valuation --code 600519
python skills/financial-data/scripts/query.py sectors --type industry --search "银行"

# 实时行情（新浪财经，盘中使用）
python skills/realtime-quote/scripts/sina_quote.py quote --codes sh600519,sz000858

# 技术分析
python skills/financial-data/scripts/tech_analysis.py market-index
python skills/financial-data/scripts/tech_analysis.py sector-macd
python skills/financial-data/scripts/tech_analysis.py weekly-downtrend --market-cap-min 50
```

### 方式二：Web API 服务（推荐）

启动 FastAPI 服务，提供 REST API + 内置定时调度。

```bash
# 启动服务
uvicorn adapters.web.app:app --host 0.0.0.0 --port 8000

# 或开发模式（自动重载）
uvicorn adapters.web.app:app --host 0.0.0.0 --port 8000 --reload
```

启动后访问 `http://localhost:8000/docs` 查看完整 API 文档（Swagger UI）。

#### API 端点一览

| 方法 | 路径 | 说明 |
|------|------|------|
| `POST` | `/screen` | 条件选股 |
| `GET` | `/quote/{code}` | 个股行情 |
| `GET` | `/realtime/{codes}` | 实时行情（新浪，盘中） |
| `GET` | `/board/{name}` | 行业板块成分股 |
| `GET` | `/financial/{code}` | 个股财务指标 |
| `GET` | `/valuation/{code}` | 个股估值 |
| `GET` | `/sectors` | 行业板块列表 |
| `POST` | `/strategy` | 运行策略选股 |
| `GET` | `/strategies` | 可用策略列表 |
| `GET` | `/schedules` | 定时任务列表 |
| `POST` | `/schedules/reload` | 重载定时任务配置 |
| `GET` | `/alerts` | 盯盘提醒列表 |
| `POST` | `/alerts/reload` | 重载盯盘提醒配置 |
| `POST` | `/report/generate` | 手动生成收盘复盘报告 |
| `GET` | `/report/latest` | 获取最新复盘报告 |
| `GET` | `/report/history` | 获取报告历史列表 |
| `GET` | `/health` | 健康检查 |

#### 环境变量

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `STOCK_API_KEY` | `""` | API 鉴权密钥，为空则不鉴权 |
| `STOCK_API_CORS_ORIGINS` | `"*"` | CORS 允许源，逗号分隔 |

设置 API 鉴权示例：

```bash
export STOCK_API_KEY="your-secret-key"

# 请求时通过 query 参数或 header 传递
curl "http://localhost:8000/health?api_key=your-secret-key"
# 或
curl -H "X-API-Key: your-secret-key" "http://localhost:8000/health"
```

### 方式三：飞书机器人

独立的飞书事件订阅处理器，用户在飞书群中直接对话使用选股功能。

```bash
# 启动飞书 handler
python adapters/feishu/handler.py
```

#### 环境变量

| 变量 | 必填 | 说明 |
|------|------|------|
| `FEISHU_APP_ID` | 是 | 飞书应用 ID |
| `FEISHU_APP_SECRET` | 是 | 飞书应用 Secret |
| `FEISHU_VERIFICATION_TOKEN` | 是 | Webhook 验证 Token |
| `FEISHU_DEV_MODE` | 否 | 设为 `1` 跳过 Token 校验（仅开发用） |
| `PORT` | 否 | 服务端口，默认 `8080` |

飞书机器人支持的自然语言指令示例：

- `选股 市盈率小于20 ROE大于15`
- `行情 600519`
- `板块 半导体`

## 定时任务配置

Web API 服务启动后会自动加载定时任务，支持三类自动任务：

### 定时选股

编辑 `adapters/user-schedules/schedules.yaml`：

```yaml
jobs:
  - name: "早盘选股 - 价值策略"
    enabled: true
    strategy: "buffett_value.yaml"    # adapters/user-strategies/ 中的文件名
    cron: "15 9 * * 1-5"             # 周一至周五 9:15
    limit: 10
    notify:
      feishu_chat_id: ""             # 留空使用 FEISHU_DEFAULT_CHAT_ID
```

### 收盘复盘报告

```yaml
jobs:
  - name: "收盘复盘报告"
    enabled: true
    type: report                      # 特殊类型：生成复盘报告
    cron: "5 15 * * 1-5"             # 周一至周五 15:05
```

复盘报告包含：
1. 大盘指数分析及明日推演（上证/深证/创业板）
2. 市场涨跌分布统计
3. 板块涨幅前 5 名 + 各板块个股前 10
4. 板块跌幅前 5 名 + 各板块个股前 10
5. 个股涨幅/跌幅前 10
6. 板块日线 MACD 底背离清单
7. 周线下跌趋势 + 30% 跌幅股票筛选
8. 所有策略选股结果汇总

### 盯盘提醒

在 `adapters/user-alerts/` 目录下创建 YAML 文件：

```yaml
name: "茅台价格提醒"
enabled: true

watchlist:
  - code: "sh600519"
    name: "贵州茅台"

interval: 30    # 检查间隔（秒）

rules:
  - type: price_above          # 价格突破
    code: "sh600519"
    threshold: 1700.0
    message: "贵州茅台突破1700！"
  - type: change_pct_above     # 涨幅超限
    code: "sh600519"
    threshold: 3.0
    message: "贵州茅台涨幅超3%！"

notify:
  feishu_chat_id: ""
```

支持的规则类型：`price_above`、`price_below`、`change_pct_above`、`change_pct_below`。

修改配置后调用 `POST /schedules/reload` 或 `POST /alerts/reload` 热加载，无需重启服务。

## 策略文件

预设策略位于 `adapters/user-strategies/`：

| 文件 | 策略 | 条件概要 |
|------|------|----------|
| `buffett_value.yaml` | 巴菲特价值投资 | PE<20, PB<3, ROE>15%, 市值>100亿 |
| `growth_high_roe.yaml` | 高成长小盘股 | PE<40, ROE>20%, 市值<200亿 |
| `dividend_blue_chip.yaml` | 红利低波蓝筹 | PE<12, PB<1.5, 市值>200亿 |
| `custom_template.yaml` | 自定义模板 | 复制后修改 |

### 自定义策略

复制模板并修改：

```bash
cp adapters/user-strategies/custom_template.yaml \
   adapters/user-strategies/my_strategy.yaml
```

策略文件格式：

```yaml
name: 策略名称
description: 策略描述

conditions:
  pe_min: 0            # 市盈率范围
  pe_max: 20
  pb_max: 3            # 市净率上限
  roe_min: 15          # ROE 下限(%)
  market_cap_min: 100  # 市值下限(亿元)

sort:
  by: 市盈率-动态
  order: asc

limit: 50
```

## Claude Code 集成

项目内置 Claude Code skill 安装脚本，可将选股能力注册为 AI Agent 工具：

```bash
bash adapters/claude-code/install.sh
```

安装后 Claude Code 可直接使用 `stock-pick`（选股）和 `stock-pick-data`（数据查询）两个 skill。

## 项目结构

```
stock-pick-skill/
├── requirements.txt              # Python 依赖
├── LICENSE                       # MIT-0
├── INSTALL.md                    # 本文件
│
├── skills/                       # 核心 CLI 脚本（Skill 层）
│   ├── select-stock/
│   │   ├── SKILL.md              # 选股 skill 说明
│   │   └── scripts/
│   │       └── stock_screen.py   # 选股引擎（screen/board/quote/strategy）
│   ├── financial-data/
│   │   ├── SKILL.md              # 数据查询 skill 说明
│   │   └── scripts/
│   │       ├── query.py          # 行情/财务/估值/板块查询
│   │       └── tech_analysis.py  # 技术分析（MACD/周线趋势）
│   └── realtime-quote/
│       └── scripts/
│           └── sina_quote.py     # 新浪实时行情
│
└── adapters/                     # 适配层
    ├── web/
    │   ├── app.py                # FastAPI Web API 服务
    │   └── feishu_push.py        # 飞书推送共享模块
    ├── feishu/
    │   └── handler.py            # 飞书机器人 Webhook 处理
    ├── claude-code/
    │   └── install.sh            # Claude Code skill 安装脚本
    ├── openclaw/
    │   └── _meta.json            # OpenClaw 元数据
    ├── user-strategies/           # 用户策略文件（YAML）
    ├── user-alerts/               # 盯盘提醒配置（YAML）
    ├── user-schedules/            # 定时任务配置（YAML）
    └── reports/                   # 复盘报告输出（自动生成）
```

## 数据源

| 数据 | 来源 | 延迟 | 说明 |
|------|------|------|------|
| 财务指标（ROE/EPS/毛利率） | 东方财富 datacenter API | 季度 | 免费直连 |
| 行情/估值（PE/PB/价格） | baostock（上交所） | T+1 | 免费直连 |
| 实时行情（盘中价格） | 新浪财经 hq.sinajs.cn | 实时 | 免费直连 |
| 行业分类 | baostock | — | 证监会行业分类 |
| 板块成分股 | 东方财富 push2 API | 日度 | 免费直连 |
| K 线数据（MACD/均线） | 东方财富 push2his API | 日度 | 免费直连 |

## 常见问题

### baostock 连接失败

baostock 直连上交所数据服务器，需要中国大陆网络环境。如果超时，检查网络是否需要代理。

```bash
# 测试连接
python -c "import baostock as bs; bs.login(); print('OK'); bs.logout()"
```

### 东方财富 API 返回空数据

API 偶发不稳定（HTTP 断连），脚本内置 3 次重试。如持续失败，稍后重试即可。

### 新浪实时行情无数据

仅在 A 股交易时段（9:30-11:30, 13:00-15:00）有实时数据。非交易时段返回的为最近一次收盘价。
