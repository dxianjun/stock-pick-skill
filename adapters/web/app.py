"""
A 股智能选股 Web API — FastAPI 服务

集成 APScheduler 实现定时选股、盯盘提醒、收盘复盘报告。

用法:
  uvicorn app:app --host 0.0.0.0 --port 8000 --reload

接口:
  POST /screen          — 条件选股
  GET  /quote/{code}    — 个股行情
  GET  /realtime/{codes} — 实时行情（新浪）
  GET  /board/{name}    — 行业板块成分股
  GET  /financial/{code} — 个股财务指标
  GET  /valuation/{code} — 个股估值
  GET  /sectors         — 行业列表
  POST /strategy        — 运行策略
  GET  /strategies      — 策略列表
  GET  /schedules       — 定时任务列表
  POST /schedules/reload — 重载定时任务
  GET  /alerts          — 盯盘提醒列表
  POST /alerts/reload   — 重载盯盘提醒
  POST /report/generate — 手动生成复盘报告
  GET  /report/latest   — 最新报告
  GET  /report/history  — 报告历史
  GET  /health          — 健康检查
"""

import asyncio
import glob
import json
import os
import re
import shutil
import sys
import tempfile
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# 确保 feishu_push 可导入
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.triggers.cron import CronTrigger
    from apscheduler.triggers.interval import IntervalTrigger
except ImportError:
    AsyncIOScheduler = None

# ---------------------------------------------------------------------------
# 路径配置
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent  # adapters/web/ → adapters/ → project root
SCRIPTS_DIR = PROJECT_ROOT / "skills"
STOCK_SCREEN = SCRIPTS_DIR / "select-stock" / "scripts" / "stock_screen.py"
QUERY_SCRIPT = SCRIPTS_DIR / "financial-data" / "scripts" / "query.py"
SINA_QUOTE_SCRIPT = SCRIPTS_DIR / "realtime-quote" / "scripts" / "sina_quote.py"
TECH_ANALYSIS = SCRIPTS_DIR / "financial-data" / "scripts" / "tech_analysis.py"
STRATEGIES_DIR = PROJECT_ROOT / "adapters" / "user-strategies"
ALERTS_DIR = PROJECT_ROOT / "adapters" / "user-alerts"
SCHEDULES_FILE = PROJECT_ROOT / "adapters" / "user-schedules" / "schedules.yaml"
REPORTS_DIR = PROJECT_ROOT / "adapters" / "reports"

# 环境变量
CORS_ORIGINS = os.environ.get("STOCK_API_CORS_ORIGINS", "*").split(",")
API_KEY = os.environ.get("STOCK_API_KEY", "")  # 设置后所有 / 开头端点需带 ?api_key=xxx

# ---------------------------------------------------------------------------
# FastAPI 应用
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(application):
    """应用生命周期：启动调度器 / 关闭调度器"""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    # 清理残留的临时目录
    import tempfile as _tf
    _tmp = _tf.gettempdir()
    for _d in os.listdir(_tmp):
        if _d.startswith(("stock_api_", "stock_")):
            try:
                shutil.rmtree(os.path.join(_tmp, _d))
            except Exception:
                pass
    try:
        sched = await _init_scheduler()
        _load_scheduled_jobs()
        _load_alert_jobs()
        sched.start()
        print("APScheduler 已启动")
    except Exception as e:
        print(f"调度器启动失败（定时功能不可用）: {e}", file=sys.stderr)
    yield
    global scheduler
    if scheduler:
        scheduler.shutdown(wait=False)
        print("APScheduler 已关闭")


app = FastAPI(title="A股智能选股 API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

CODE_PATTERN = re.compile(r"^\d{6}$")
SAFE_TEXT_PATTERN = re.compile(r"^[\u4e00-\u9fff\w\s,.\-+%]+$")  # 中英文/数字/常用符号


# ---------------------------------------------------------------------------
# API Key 认证中间件 (C3)
# ---------------------------------------------------------------------------

@app.middleware("http")
async def api_key_middleware(request, call_next):
    """如果设置了 STOCK_API_KEY，则校验请求中的 api_key 参数或 Header"""
    if API_KEY:
        key = request.query_params.get("api_key") or request.headers.get("X-API-Key", "")
        if key != API_KEY:
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
    return await call_next(request)

# ---------------------------------------------------------------------------
# APScheduler
# ---------------------------------------------------------------------------

scheduler = None  # 延迟初始化
_scheduler_lock = asyncio.Lock() if hasattr(asyncio, "Lock") else None


async def _init_scheduler():
    """线程安全地初始化调度器（仅调用一次）"""
    global scheduler
    if scheduler is None:
        if AsyncIOScheduler is None:
            raise RuntimeError("请安装依赖: pip install apscheduler")
        scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
    return scheduler


def _get_scheduler():
    """获取已初始化的调度器（同步，仅在 startup 后调用）"""
    if scheduler is None:
        raise RuntimeError("调度器未初始化")
    return scheduler


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _validate_code(code: str) -> str:
    code = code.strip()
    if not CODE_PATTERN.match(code):
        raise HTTPException(status_code=400, detail=f"无效的股票代码: {code}（需6位数字）")
    return code


def _sanitize_text(text: str, max_len: int = 200, field: str = "参数") -> str:
    """清理用户输入文本，防止注入"""
    text = text.strip()[:max_len]
    if text and not SAFE_TEXT_PATTERN.match(text):
        raise HTTPException(status_code=400, detail=f"{field}包含非法字符")
    return text


async def _run_async(script: Path, args: list, timeout: int = 180) -> dict:
    """异步执行 Python 脚本，不阻塞事件循环"""
    output_dir = tempfile.mkdtemp(prefix="stock_api_")
    cmd = [sys.executable, str(script)] + args
    if script.name == "stock_screen.py" and "--format" not in args:
        subcmd = args[0] if args else ""
        if subcmd in ("screen", "board", "strategy"):
            cmd.extend(["--format", "json", "--output-dir", output_dir])
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        stdout_str = stdout.decode("utf-8", errors="replace").strip()

        files = sorted(glob.glob(os.path.join(output_dir, "stock_screen_*.json")))
        if files:
            with open(files[-1]) as f:
                return json.load(f)
        # 尝试解析整个 stdout 为 JSON
        if stdout_str.startswith("{"):
            try:
                return json.loads(stdout_str)
            except json.JSONDecodeError:
                pass
        for line in reversed(stdout_str.split("\n")):
            line = line.strip()
            if line.startswith("{") and '"status"' in line:
                return json.loads(line)
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace")[-500:]
            return {"status": -1, "message": err or "执行失败"}
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        return {"status": -1, "message": "查询超时"}
    except json.JSONDecodeError:
        return {"status": -1, "message": "结果解析失败"}
    finally:
        try:
            shutil.rmtree(output_dir, ignore_errors=True)
        except Exception:
            pass
    return {"status": 0, "message": "ok", "data": {}}


# ---------------------------------------------------------------------------
# 飞书推送（可选依赖）
# ---------------------------------------------------------------------------

def _get_feishu_push():
    """延迟导入飞书推送模块"""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from feishu_push import push_card_message, get_default_chat_id
    return push_card_message, get_default_chat_id


def _push_to_feishu(card_json: str, chat_id: str = ""):
    """推送飞书卡片，失败静默"""
    try:
        push_card_message, get_default_chat_id = _get_feishu_push()
        target = chat_id or get_default_chat_id()
        if not target:
            print("未配置飞书推送目标，跳过推送", file=sys.stderr)
            return False
        return push_card_message(target, card_json)
    except Exception as e:
        print(f"飞书推送失败: {e}", file=sys.stderr)
        return False


# ---------------------------------------------------------------------------
# YAML 加载
# ---------------------------------------------------------------------------

def _load_yaml(path: Path) -> dict | None:
    try:
        import yaml
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            print(f"YAML 格式错误 {path}: 期望字典，得到 {type(data).__name__}", file=sys.stderr)
            return None
        return data
    except Exception as e:
        print(f"加载 YAML 失败 {path}: {e}", file=sys.stderr)
        return None


# ---------------------------------------------------------------------------
# 调度器：定时选股
# ---------------------------------------------------------------------------

def _load_scheduled_jobs():
    """从 schedules.yaml 加载定时任务"""
    if not SCHEDULES_FILE.exists():
        print(f"调度配置不存在: {SCHEDULES_FILE}")
        return

    config = _load_yaml(SCHEDULES_FILE)
    if not config:
        return

    sched = _get_scheduler()
    jobs = config.get("jobs", [])

    for job_cfg in jobs:
        if not job_cfg.get("enabled", True):
            continue

        name = job_cfg.get("name", "unnamed")
        cron_str = job_cfg.get("cron", "")
        parts = cron_str.split()
        if len(parts) != 5:
            print(f"跳过无效 cron: {name} -> {cron_str}", file=sys.stderr)
            continue

        try:
            trigger = CronTrigger(
                minute=parts[0], hour=parts[1],
                day=parts[2], month=parts[3], day_of_week=parts[4],
                timezone="Asia/Shanghai",
            )
        except Exception as e:
            print(f"cron 解析失败 {name}: {e}", file=sys.stderr)
            continue

        if job_cfg.get("type") == "report":
            sched.add_job(_generate_daily_report, trigger, id=f"report_{name}",
                          replace_existing=True, kwargs={"job_config": job_cfg})
        else:
            strategy = job_cfg.get("strategy", "")
            sched.add_job(_run_strategy_job, trigger, id=f"strategy_{name}",
                          replace_existing=True, kwargs={"job_config": job_cfg})

        print(f"已注册定时任务: {name} ({cron_str})")


async def _run_strategy_job(job_config: dict):
    """定时任务回调：运行策略并推送飞书"""
    name = job_config.get("name", "")
    strategy_file = job_config.get("strategy", "")
    limit = job_config.get("limit", 50)
    chat_id = job_config.get("notify", {}).get("feishu_chat_id", "")

    strategy_path = STRATEGIES_DIR / strategy_file
    if not strategy_path.exists():
        print(f"策略文件不存在: {strategy_file}", file=sys.stderr)
        return

    print(f"[定时任务] 运行策略: {name}")
    args = ["strategy", "--config", str(strategy_path), "--limit", str(limit),
            "--format", "json"]
    result = await _run_async(STOCK_SCREEN, args)

    if result.get("status") == 0 and result.get("data", {}).get("result", {}).get("dataList"):
        from feishu_push import build_strategy_card
        card = build_strategy_card(result, name)
        _push_to_feishu(card, chat_id)
    else:
        print(f"[定时任务] {name}: 无结果或查询失败")


# ---------------------------------------------------------------------------
# 调度器：盯盘提醒
# ---------------------------------------------------------------------------

def _load_alert_jobs():
    """从 user-alerts/ 目录加载盯盘规则"""
    if not ALERTS_DIR.exists():
        return

    sched = _get_scheduler()

    for alert_file in sorted(ALERTS_DIR.glob("*.yaml")):
        if alert_file.name.startswith("custom_") or alert_file.name.startswith("_"):
            continue

        config = _load_yaml(alert_file)
        if not config or not config.get("enabled", True):
            continue

        name = config.get("name", alert_file.stem)
        interval = max(config.get("interval", 30), 10)

        sched.add_job(
            _check_alerts,
            IntervalTrigger(seconds=interval, timezone="Asia/Shanghai"),
            id=f"alert_{alert_file.stem}",
            replace_existing=True,
            kwargs={"alert_config": config},
        )
        print(f"已注册盯盘规则: {name} (间隔 {interval}s)")


def _evaluate_rule(rule: dict, quote: dict) -> bool:
    """评估单条提醒规则"""
    rule_type = rule.get("type", "")
    threshold = rule.get("threshold", 0)
    rule_code = rule.get("code", "")

    # 匹配代码 — 统一为纯6位数字比较
    q_code = str(quote.get("代码", "")).strip()
    r_code = rule_code.strip().lstrip("shszbj")
    if r_code != q_code:
        return False

    try:
        price = float(quote.get("当前价", 0))
        change_pct = float(quote.get("涨跌幅", 0))
    except (ValueError, TypeError):
        return False

    if rule_type == "price_above":
        return price > threshold
    elif rule_type == "price_below":
        return price < threshold
    elif rule_type == "change_pct_above":
        return change_pct > threshold
    elif rule_type == "change_pct_below":
        return change_pct < threshold
    return False


# 告警去重：记录最近触发时间，同一规则5分钟内不重复推送
_alert_fired_cache: dict[str, datetime] = {}
ALERT_COOLDOWN_SECONDS = 300  # 5 分钟


async def _check_alerts(alert_config: dict):
    """盯盘提醒回调：获取实时行情并检查规则"""
    # 只在交易时间检查
    now = datetime.now()
    weekday = now.weekday()
    if weekday >= 5:
        return
    t = now.hour * 100 + now.minute
    if not ((930 <= t <= 1130) or (1300 <= t <= 1500)):
        return

    watchlist = alert_config.get("watchlist", [])
    rules = alert_config.get("rules", [])
    if not watchlist or not rules:
        return

    codes = [w["code"] for w in watchlist]
    name_map = {w["code"]: w.get("name", "") for w in watchlist}

    # 调用新浪行情
    result = await _run_async(SINA_QUOTE_SCRIPT, ["quote", "--codes", ",".join(codes), "--format", "json"],
                              timeout=15)
    quotes = result.get("data", {}).get("result", {}).get("dataList", [])
    if not quotes:
        return

    chat_id = alert_config.get("notify", {}).get("feishu_chat_id", "")

    for quote in quotes:
        for rule in rules:
            if _evaluate_rule(rule, quote):
                # 告警去重：同规则同股票 5 分钟内不重复
                cache_key = f"{rule.get('code', '')}_{rule.get('type', '')}_{rule.get('threshold', '')}"
                last_fired = _alert_fired_cache.get(cache_key)
                if last_fired and (now - last_fired).total_seconds() < ALERT_COOLDOWN_SECONDS:
                    continue
                _alert_fired_cache[cache_key] = now

                msg = rule.get("message", "触发提醒")
                from feishu_push import build_alert_card
                card = build_alert_card(
                    stock_name=quote.get("名称", ""),
                    stock_code=quote.get("代码", ""),
                    rule_msg=msg,
                    current_price=quote.get("当前价", "-"),
                    change_pct=float(quote.get("涨跌幅", 0)),
                )
                _push_to_feishu(card, chat_id)


# ---------------------------------------------------------------------------
# 调度器：复盘报告
# ---------------------------------------------------------------------------

async def _generate_daily_report(job_config: dict = None, date: str = None):
    """生成收盘复盘报告（增强版：大盘分析 + 板块详情 + 技术分析）"""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    target_date = date or datetime.now().strftime("%Y-%m-%d")

    print(f"[复盘报告] 生成 {target_date} 报告...")

    report = {
        "date": target_date,
        "generated_at": datetime.now().isoformat(),
        "market_indices": {},        # 大盘指数分析及明日推演
        "market_summary": {},        # 涨跌分布
        "sector_top5": [],           # 板块涨幅前5 + 成分股
        "sector_bottom5": [],        # 板块跌幅前5 + 成分股
        "top_gainers": [],           # 个股涨幅前10
        "top_losers": [],            # 个股跌幅前10
        "macd_divergence": {},       # MACD底背离
        "weekly_downtrend": {},      # 周线下跌趋势
        "strategy_results": {},      # 策略选股结果
    }

    # ── 1. 大盘指数分析 + 量能 + 明日推演 ──
    print("  [1/6] 大盘指数分析...")
    try:
        idx_result = await _run_async(
            TECH_ANALYSIS, ["market-index", "--format", "json"], timeout=60)
        report["market_indices"] = idx_result.get("data", {})
    except Exception as e:
        print(f"  大盘指数分析失败: {e}", file=sys.stderr)

    # ── 2. 市场涨跌分布 + 个股排行 ──
    print("  [2/6] 市场涨跌分布...")
    try:
        import requests as req
        s = req.Session()
        s.trust_env = False
        s.headers.update({"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})
        sina_rank_url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"

        # 涨幅前 10
        r_up = s.get(sina_rank_url, params={
            "page": 1, "num": 10, "sort": "changepercent", "asc": 0, "node": "hs_a",
        }, timeout=15)
        up_data = r_up.json() if r_up.text.strip().startswith("[") else []
        report["top_gainers"] = [
            {"代码": st.get("code", ""), "名称": st.get("name", ""),
             "涨跌幅": float(st.get("changepercent", 0)), "最新价": st.get("trade", "-")}
            for st in up_data[:10]
        ]

        # 跌幅前 10
        r_down = s.get(sina_rank_url, params={
            "page": 1, "num": 10, "sort": "changepercent", "asc": 1, "node": "hs_a",
        }, timeout=15)
        down_data = r_down.json() if r_down.text.strip().startswith("[") else []
        report["top_losers"] = [
            {"代码": st.get("code", ""), "名称": st.get("name", ""),
             "涨跌幅": float(st.get("changepercent", 0)), "最新价": st.get("trade", "-")}
            for st in down_data[:10]
        ]

        # 涨跌分布
        r_all = s.get(sina_rank_url, params={
            "page": 1, "num": 5000, "sort": "symbol", "asc": 1, "node": "hs_a",
        }, timeout=15)
        all_data = r_all.json() if r_all.text.strip().startswith("[") else []
        advance = sum(1 for st in all_data if float(st.get("changepercent", 0)) > 0)
        decline_cnt = sum(1 for st in all_data if float(st.get("changepercent", 0)) < 0)
        limit_up = sum(1 for st in all_data if float(st.get("changepercent", 0)) >= 9.5)
        limit_down = sum(1 for st in all_data if float(st.get("changepercent", 0)) <= -9.5)
        report["market_summary"] = {
            "advance_count": advance,
            "decline_count": decline_cnt,
            "total": len(all_data),
            "limit_up_count": limit_up,
            "limit_down_count": limit_down,
        }
    except Exception as e:
        print(f"  市场数据获取失败: {e}", file=sys.stderr)

    # ── 3. 板块涨跌幅前5 + 成分股 ──
    print("  [3/6] 板块排行及成分股...")
    try:
        import requests as req
        s2 = req.Session()
        s2.trust_env = False
        s2.headers.update({"User-Agent": "Mozilla/5.0", "Referer": "https://quote.eastmoney.com/"})

        # 板块排行 (东方财富板块列表API)
        clist_url = "https://push2.eastmoney.com/api/qt/clist/get"

        # 涨幅前5板块
        r_top = s2.get(clist_url, params={
            "pn": 1, "pz": 5, "po": 1, "np": 1, "fltt": 2, "invt": 2,
            "fid": "f3", "fs": "m:90+t:2+f:!50",
            "fields": "f2,f3,f12,f14",
        }, timeout=10)
        top_sectors = r_top.json().get("data", {}).get("diff", [])

        for item in top_sectors:
            sector_code = item.get("f12", "")
            sector_name = item.get("f14", "")
            sector_chg = float(item.get("f3", 0))
            if not sector_code:
                continue
            stocks = []
            try:
                r_st = s2.get(clist_url, params={
                    "pn": 1, "pz": 10, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                    "fid": "f3", "fs": f"b:{sector_code}",
                    "fields": "f2,f3,f12,f14",
                }, timeout=10)
                for st in r_st.json().get("data", {}).get("diff", []):
                    stocks.append({
                        "代码": st.get("f12", ""), "名称": st.get("f14", ""),
                        "涨跌幅": float(st.get("f3", 0)), "最新价": st.get("f2", "-"),
                    })
            except Exception:
                pass
            report["sector_top5"].append({
                "板块名称": sector_name, "涨跌幅": sector_chg,
                "涨幅前10": stocks[:10],
            })

        # 跌幅前5板块
        r_bot = s2.get(clist_url, params={
            "pn": 1, "pz": 5, "po": 0, "np": 1, "fltt": 2, "invt": 2,
            "fid": "f3", "fs": "m:90+t:2+f:!50",
            "fields": "f2,f3,f12,f14",
        }, timeout=10)
        bot_sectors = r_bot.json().get("data", {}).get("diff", [])

        for item in bot_sectors:
            sector_code = item.get("f12", "")
            sector_name = item.get("f14", "")
            sector_chg = float(item.get("f3", 0))
            if not sector_code:
                continue
            stocks = []
            try:
                r_st = s2.get(clist_url, params={
                    "pn": 1, "pz": 10, "po": 0, "np": 1, "fltt": 2, "invt": 2,
                    "fid": "f3", "fs": f"b:{sector_code}",
                    "fields": "f2,f3,f12,f14",
                }, timeout=10)
                for st in r_st.json().get("data", {}).get("diff", []):
                    stocks.append({
                        "代码": st.get("f12", ""), "名称": st.get("f14", ""),
                        "涨跌幅": float(st.get("f3", 0)), "最新价": st.get("f2", "-"),
                    })
            except Exception:
                pass
            report["sector_bottom5"].append({
                "板块名称": sector_name, "涨跌幅": sector_chg,
                "跌幅前10": stocks[:10],
            })
    except Exception as e:
        print(f"  板块数据获取失败: {e}", file=sys.stderr)

    # ── 4. MACD底背离 ──
    print("  [4/6] 板块MACD底背离检测...")
    try:
        macd_result = await _run_async(
            TECH_ANALYSIS, ["sector-macd", "--format", "json"], timeout=120)
        report["macd_divergence"] = macd_result.get("data", {})
    except Exception as e:
        print(f"  MACD分析失败: {e}", file=sys.stderr)

    # ── 5. 周线下跌趋势 + 30%跌幅 ──
    print("  [5/6] 周线下跌趋势筛选(可能需要1-2分钟)...")
    try:
        dt_result = await _run_async(
            TECH_ANALYSIS,
            ["weekly-downtrend", "--market-cap-min", "50", "--format", "json"],
            timeout=300,
        )
        report["weekly_downtrend"] = dt_result.get("data", {})
    except Exception as e:
        print(f"  周线趋势分析失败: {e}", file=sys.stderr)

    # ── 6. 运行策略 ──
    print("  [6/6] 运行策略...")
    if STRATEGIES_DIR.exists():
        for strategy_file in STRATEGIES_DIR.glob("*.yaml"):
            if strategy_file.name.startswith("custom_") or strategy_file.name.startswith("_"):
                continue
            cfg = _load_yaml(strategy_file)
            if not cfg:
                continue
            strategy_name = cfg.get("name", strategy_file.stem)
            print(f"    运行策略: {strategy_name}")
            result = await _run_async(
                STOCK_SCREEN,
                ["strategy", "--config", str(strategy_file), "--limit", "10", "--format", "json"],
                timeout=180,
            )
            total = result.get("data", {}).get("result", {}).get("total", 0)
            top = result.get("data", {}).get("result", {}).get("dataList", [])[:5]
            report["strategy_results"][strategy_file.name] = {
                "strategy_name": strategy_name,
                "total": total,
                "top_5": top,
            }

    # ── 保存报告 ──
    report_path = REPORTS_DIR / f"report_{target_date.replace('-', '')}.json"
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"  报告已保存: {report_path}")

    # ── 推送飞书 ──
    chat_id = ""
    if job_config:
        chat_id = job_config.get("notify", {}).get("feishu_chat_id", "")
    try:
        from feishu_push import build_report_card
        card = build_report_card(report)
        _push_to_feishu(card, chat_id)
    except Exception as e:
        print(f"  飞书推送失败: {e}", file=sys.stderr)

    return report


# ---------------------------------------------------------------------------
# API 端点：原有功能
# ---------------------------------------------------------------------------

class ScreenRequest(BaseModel):
    keyword: str | None = Field(None, description="自然语言选股条件")
    pe_min: float | None = None
    pe_max: float | None = None
    pb_min: float | None = None
    pb_max: float | None = None
    roe_min: float | None = None
    price_min: float | None = None
    price_max: float | None = None
    turnover_min: float | None = None
    chg_min: float | None = None
    chg_max: float | None = None
    market_cap_min: float | None = Field(None, description="总市值最小(亿)")
    market_cap_max: float | None = Field(None, description="总市值最大(亿)")
    sort_by: str = "市盈率-动态"
    sort_order: str = "asc"
    limit: int = Field(50, ge=1, le=500)
    trade_date: str | None = None


@app.post("/screen")
async def screen_stocks(req: ScreenRequest):
    """条件选股"""
    args = ["screen"]
    if req.keyword:
        args.extend(["--keyword", _sanitize_text(req.keyword, 200, "选股条件")])
    for field_name, flag in [
        ("pe_min", "--pe-min"), ("pe_max", "--pe-max"),
        ("pb_min", "--pb-min"), ("pb_max", "--pb-max"),
        ("price_min", "--price-min"), ("price_max", "--price-max"),
        ("turnover_min", "--turnover-min"),
        ("chg_min", "--chg-min"), ("chg_max", "--chg-max"),
        ("roe_min", "--roe-min"),
        ("market_cap_min", "--market-cap-min"), ("market_cap_max", "--market-cap-max"),
    ]:
        val = getattr(req, field_name, None)
        if val is not None:
            args.extend([flag, str(val)])
    args.extend(["--sort-by", req.sort_by, "--sort-order", req.sort_order, "--limit", str(req.limit)])
    if req.trade_date:
        args.extend(["--trade-date", req.trade_date])
    return await _run_async(STOCK_SCREEN, args, timeout=300)


@app.get("/quote/{code}")
async def get_quote(code: str):
    """个股行情（T+1）"""
    code = _validate_code(code)
    return await _run_async(STOCK_SCREEN, ["quote", "--codes", code])


@app.get("/realtime/{codes}")
async def get_realtime(codes: str):
    """实时行情（新浪财经，盘中实时）"""
    if not codes.strip():
        raise HTTPException(status_code=400, detail="请提供股票代码")
    _sanitize_text(codes, 500, "股票代码")
    return await _run_async(SINA_QUOTE_SCRIPT, ["quote", "--codes", codes, "--format", "json"], timeout=15)


@app.get("/board/{name}")
async def get_board(name: str):
    """行业板块成分股"""
    if not name.strip():
        raise HTTPException(status_code=400, detail="板块名称不能为空")
    return await _run_async(STOCK_SCREEN, ["board", "--industry", _sanitize_text(name, 50, "板块名称")])


@app.get("/financial/{code}")
async def get_financial(code: str):
    """个股财务指标"""
    code = _validate_code(code)
    return await _run_async(QUERY_SCRIPT, ["financial", "--code", code, "--json"])


@app.get("/valuation/{code}")
async def get_valuation(code: str):
    """个股估值"""
    code = _validate_code(code)
    return await _run_async(QUERY_SCRIPT, ["valuation", "--code", code, "--json"])


@app.get("/sectors")
async def get_sectors(search: str | None = None):
    """行业列表"""
    args = ["sectors", "--type", "industry"]
    if search:
        args.extend(["--search", _sanitize_text(search, 50, "搜索关键词")])
    return await _run_async(QUERY_SCRIPT, args)


@app.post("/strategy")
async def run_strategy(config_path: str = Query(..., description="策略文件名或绝对路径"),
                       limit: int | None = None):
    """运行策略配置文件"""
    p = Path(config_path)
    if not p.is_absolute():
        p = STRATEGIES_DIR / config_path
    # 防止路径遍历：确保解析后的路径在策略目录内
    p = p.resolve()
    strategies_resolved = STRATEGIES_DIR.resolve()
    if not p.is_relative_to(strategies_resolved):
        raise HTTPException(status_code=400, detail="非法路径")
    if not p.exists() or not p.is_file():
        raise HTTPException(status_code=404, detail=f"策略文件不存在: {config_path}")
    args = ["strategy", "--config", str(p)]
    if limit:
        args.extend(["--limit", str(limit)])
    return await _run_async(STOCK_SCREEN, args, timeout=300)


@app.get("/strategies")
async def list_strategies():
    """列出可用的预设策略"""
    strategies = []
    if STRATEGIES_DIR.exists():
        for f in sorted(STRATEGIES_DIR.glob("*.yaml")):
            if f.name.startswith("custom_") or f.name.startswith("_"):
                continue
            content = f.read_text(encoding="utf-8")
            try:
                import yaml
                cfg = yaml.safe_load(content)
                strategies.append({
                    "file": f.name,
                    "name": cfg.get("name", f.stem),
                    "description": cfg.get("description", ""),
                })
            except Exception:
                strategies.append({"file": f.name, "name": f.stem, "description": ""})
    return {"strategies": strategies}


# ---------------------------------------------------------------------------
# API 端点：定时任务管理
# ---------------------------------------------------------------------------

@app.get("/schedules")
async def list_schedules():
    """列出所有定时任务及其下次运行时间"""
    sched = _get_scheduler()
    jobs = []
    for job in sched.get_jobs():
        next_run = job.next_run_time.isoformat() if job.next_run_time else None
        jobs.append({
            "id": job.id,
            "name": job.name,
            "next_run": next_run,
            "trigger": str(job.trigger),
        })
    return {"jobs": jobs}


@app.post("/schedules/reload")
async def reload_schedules():
    """重新加载定时任务配置"""
    sched = _get_scheduler()
    # 移除旧的 strategy/report 作业
    for job in sched.get_jobs():
        if job.id.startswith(("strategy_", "report_")):
            job.remove()
    _load_scheduled_jobs()
    return {"ok": True, "message": "定时任务已重新加载"}


# ---------------------------------------------------------------------------
# API 端点：盯盘提醒管理
# ---------------------------------------------------------------------------

@app.get("/alerts")
async def list_alerts():
    """列出所有盯盘提醒规则"""
    alerts = []
    if ALERTS_DIR.exists():
        for f in sorted(ALERTS_DIR.glob("*.yaml")):
            if f.name.startswith("custom_") or f.name.startswith("_"):
                continue
            cfg = _load_yaml(f)
            if cfg:
                alerts.append({
                    "file": f.name,
                    "name": cfg.get("name", f.stem),
                    "enabled": cfg.get("enabled", True),
                    "watchlist_count": len(cfg.get("watchlist", [])),
                    "rules_count": len(cfg.get("rules", [])),
                    "interval": cfg.get("interval", 30),
                })
    return {"alerts": alerts}


@app.post("/alerts/reload")
async def reload_alerts():
    """重新加载盯盘提醒配置"""
    sched = _get_scheduler()
    for job in sched.get_jobs():
        if job.id.startswith("alert_"):
            job.remove()
    _load_alert_jobs()
    return {"ok": True, "message": "盯盘提醒已重新加载"}


# ---------------------------------------------------------------------------
# API 端点：复盘报告
# ---------------------------------------------------------------------------

_report_last_generated: datetime | None = None
REPORT_RATE_LIMIT_SECONDS = 300


@app.post("/report/generate")
async def generate_report(date: str | None = None):
    """手动触发复盘报告生成"""
    global _report_last_generated
    now = datetime.now()
    if _report_last_generated and (now - _report_last_generated).total_seconds() < REPORT_RATE_LIMIT_SECONDS:
        raise HTTPException(status_code=429, detail="报告生成过于频繁，请5分钟后再试")
    _report_last_generated = now
    report = await _generate_daily_report(date=date)
    return report


@app.get("/report/latest")
async def get_latest_report():
    """获取最新报告"""
    if not REPORTS_DIR.exists():
        return {"status": -1, "message": "暂无报告"}
    files = sorted(REPORTS_DIR.glob("report_*.json"))
    if not files:
        return {"status": -1, "message": "暂无报告"}
    with open(files[-1]) as f:
        return json.load(f)


@app.get("/report/history")
async def list_reports(limit: int = 10):
    """列出历史报告"""
    if not REPORTS_DIR.exists():
        return {"reports": []}
    files = sorted(REPORTS_DIR.glob("report_*.json"), reverse=True)[:limit]
    reports = []
    for f in files:
        try:
            with open(f) as fh:
                data = json.load(fh)
                reports.append({
                    "file": f.name,
                    "date": data.get("date", ""),
                    "generated_at": data.get("generated_at", ""),
                })
        except Exception:
            reports.append({"file": f.name, "date": "", "generated_at": ""})
    return {"reports": reports}


# ---------------------------------------------------------------------------
# 健康检查
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    try:
        sched = _get_scheduler()
        running = getattr(sched, "running", False)
        job_count = len(sched.get_jobs()) if running else 0
    except Exception:
        running, job_count = False, 0
    return {
        "status": "ok",
        "service": "stock-pick-api",
        "version": "2.0.0",
        "scheduler_running": running,
        "scheduled_jobs": job_count,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
