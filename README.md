# stock-pick-skill

A 股选股与分析技能集合，提供从“条件筛选 -> 数据查询 -> 实时行情 -> 技术分析 -> 自动化推送”的完整链路。

本仓库可作为：
- 命令行工具集（CLI）
- FastAPI 服务
- 飞书机器人后端
- OpenClaw / Claude Code 可注册技能包

## 功能概览

### 1) 选股引擎 (`stock-pick`)
- 条件选股：PE/PB/ROE/市值/价格/涨跌幅/换手率等
- 自然语言选股：`--keyword` 输入中文筛选条件
- 板块成分股查询：行业板块（概念板块依赖网络环境）
- 策略选股：读取 YAML 策略配置并执行
- 输出格式：`table` / `json` / `csv` / `all`

入口脚本：`skills/select-stock/scripts/stock_screen.py`

### 2) 金融数据查询 (`stock-pick-data`)
- 个股行情
- 财务指标（ROE/ROA/毛利率等）
- 估值指标（PE/PB/PS/市值）
- 行业/概念板块列表查询

入口脚本：`skills/financial-data/scripts/query.py`

### 3) 实时行情 (`stock-realtime`)
- 盘中实时行情查询（新浪财经）
- 支持 `sh600519` / `sz000858` / `600519` 等代码格式

入口脚本：`skills/realtime-quote/scripts/sina_quote.py`

### 4) 技术分析 (`stock-tech-analysis`)
- 大盘指数分析与次日推演（均线/MACD/量能）
- 板块 MACD 底背离检测
- 周线下跌趋势 + 大幅回撤筛选

入口脚本：`skills/tech-analysis/scripts/tech_analysis.py`

### 5) Web API + 自动任务
`adapters/web/app.py` 提供 REST API，并内置 APScheduler：
- 定时策略选股
- 盘中盯盘提醒
- 收盘复盘报告生成与历史查询

### 6) 飞书机器人
`adapters/feishu/handler.py` 提供飞书事件订阅 webhook，可在群聊中触发：
- 选股
- 行情查询

## 数据来源

- baostock
- 东方财富相关公开接口
- 新浪财经行情接口

说明：项目设计为免 API Key（第三方数据源本身可用性与稳定性受外部环境影响）。

## 环境要求

- Python >= 3.10
- 建议中国大陆网络环境（部分源对网络较敏感）

## 安装

### 方式 A：快速安装
```bash
bash setup.sh
```

### 方式 B：手动安装
```bash
pip install -r requirements.txt
```

依赖见 `requirements.txt`：
- baostock
- pandas
- requests
- fastapi
- uvicorn
- pydantic
- pyyaml
- lark-oapi
- apscheduler

## CLI 使用示例

### 1) 条件选股
```bash
python skills/select-stock/scripts/stock_screen.py screen --keyword "市盈率小于20且ROE大于15"
python skills/select-stock/scripts/stock_screen.py screen --pe-max 20 --roe-min 15 --limit 20
```

### 2) 策略选股
```bash
python skills/select-stock/scripts/stock_screen.py strategy --config skills/select-stock/strategies/buffett_value.yaml
python skills/select-stock/scripts/stock_screen.py strategy --config skills/select-stock/strategies/buffett_value.yaml --limit 10
```

### 3) 板块与行情
```bash
python skills/select-stock/scripts/stock_screen.py board --industry "半导体"
python skills/select-stock/scripts/stock_screen.py quote --codes 600519,000858
```

### 4) 金融数据
```bash
python skills/financial-data/scripts/query.py quote --code 600519
python skills/financial-data/scripts/query.py financial --code 600519 --periods 4
python skills/financial-data/scripts/query.py valuation --code 600519
python skills/financial-data/scripts/query.py sectors --type industry --search "银行"
```

### 5) 实时行情
```bash
python skills/realtime-quote/scripts/sina_quote.py quote --codes sh600519,sz000858 --format table
```

### 6) 技术分析
```bash
python skills/tech-analysis/scripts/tech_analysis.py market-index --format json
python skills/tech-analysis/scripts/tech_analysis.py sector-macd --format json
python skills/tech-analysis/scripts/tech_analysis.py weekly-downtrend --market-cap-min 50 --format json
```

## Web API 使用

启动服务：
```bash
uvicorn adapters.web.app:app --host 0.0.0.0 --port 8000
```

文档地址：
- `http://localhost:8000/docs`

主要接口：
- `POST /screen`
- `GET /quote/{code}`
- `GET /realtime/{codes}`
- `GET /board/{name}`
- `GET /financial/{code}`
- `GET /valuation/{code}`
- `GET /sectors`
- `POST /strategy`
- `GET /strategies`
- `GET /schedules`
- `POST /schedules/reload`
- `GET /alerts`
- `POST /alerts/reload`
- `POST /report/generate`
- `GET /report/latest`
- `GET /report/history`
- `GET /health`

可选鉴权环境变量：
- `STOCK_API_KEY`
- `STOCK_API_CORS_ORIGINS`

## 飞书机器人使用

启动：
```bash
python adapters/feishu/handler.py
```

环境变量：
- `FEISHU_APP_ID`
- `FEISHU_APP_SECRET`
- `FEISHU_VERIFICATION_TOKEN`
- `FEISHU_DEV_MODE`（开发阶段可选）
- `PORT`（默认 8080）

## 配置文件说明

- 策略配置：`skills/select-stock/strategies/*.yaml`
- 定时任务：`adapters/user-schedules/schedules.yaml`
- 盯盘提醒：`adapters/user-alerts/*.yaml`
- 复盘报告输出：`adapters/reports/`

## 目录结构

```text
stock-pick-skill/
├── skills/
│   ├── select-stock/
│   ├── financial-data/
│   ├── realtime-quote/
│   └── tech-analysis/
├── adapters/
│   ├── web/
│   ├── feishu/
│   ├── user-strategies/
│   ├── user-schedules/
│   ├── user-alerts/
│   └── reports/
├── requirements.txt
├── setup.sh
└── INSTALL.md
```

## 注意事项

- 第三方数据接口可能出现波动，建议在生产场景加入重试与兜底。
- 实时行情与飞书提醒建议仅在交易时段使用，减少无效请求。
- 若需对外开放 API，建议配置 `STOCK_API_KEY` 并收紧 CORS。
