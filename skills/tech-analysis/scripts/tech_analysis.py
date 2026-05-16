"""
技术分析工具

板块MACD底背离检测、周线下跌趋势筛选、大盘指数分析。

数据源: 东方财富行情API (kline + 排行)

用法:
  python tech_analysis.py market-index [--format json]
  python tech_analysis.py sector-macd [--format json]
  python tech_analysis.py weekly-downtrend [--market-cap-min 50] [--format json]
"""

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

try:
    import requests
except ImportError:
    print("请安装 requests: pip install requests", file=sys.stderr)
    sys.exit(1)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)",
    "Referer": "https://quote.eastmoney.com/",
}

KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
CLIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
STOCK_GET_URL = "https://push2.eastmoney.com/api/qt/stock/get"

# 模块级共享 Session（复用连接池）
_shared_session = None


def _session():
    global _shared_session
    if _shared_session is None:
        _shared_session = requests.Session()
        _shared_session.trust_env = False
        _shared_session.headers.update(HEADERS)
    return _shared_session


def _request(url, params, max_retries=3, timeout=10):
    """带重试的 HTTP GET"""
    for attempt in range(max_retries):
        try:
            return _session().get(url, params=params, timeout=timeout)
        except Exception:
            if attempt == max_retries - 1:
                raise
            import time
            time.sleep(0.3 * (attempt + 1))
    return None


# ---------------------------------------------------------------------------
# K线数据
# ---------------------------------------------------------------------------

def fetch_kline(secid, klt=101, count=50, end_date="20500101"):
    """获取K线数据 (东方财富)
    klt: 101=日线, 102=周线
    Returns: list of dicts
    """
    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": klt, "fqt": 1, "lmt": count, "end": end_date,
    }
    try:
        r = _request(KLINE_URL, params, timeout=10)
        klines = r.json().get("data", {}).get("klines", [])
    except Exception:
        return []

    rows = []
    for line in klines:
        p = line.split(",")
        if len(p) < 9:
            continue
        rows.append({
            "date": p[0],
            "open": float(p[1]) if p[1] != "-" else 0,
            "close": float(p[2]) if p[2] != "-" else 0,
            "high": float(p[3]) if p[3] != "-" else 0,
            "low": float(p[4]) if p[4] != "-" else 0,
            "volume": float(p[5]) if p[5] != "-" else 0,
            "amount": float(p[6]) if p[6] != "-" else 0,
            "change_pct": float(p[8]) if p[8] != "-" else 0,
        })
    return rows


# ---------------------------------------------------------------------------
# MACD 计算
# ---------------------------------------------------------------------------

def compute_macd(closes, fast=12, slow=26, signal=9):
    """计算 MACD (DIF, DEA, MACD柱)"""
    if len(closes) < slow + signal:
        return [], [], []

    def _ema(data, period):
        result = [data[0]]
        k = 2 / (period + 1)
        for v in data[1:]:
            result.append(v * k + result[-1] * (1 - k))
        return result

    ema_f = _ema(closes, fast)
    ema_s = _ema(closes, slow)
    dif = [a - b for a, b in zip(ema_f, ema_s)]
    dea = _ema(dif, signal)
    hist = [2 * (d - e) for d, e in zip(dif, dea)]
    return dif, dea, hist


def detect_bottom_divergence(klines, window=30):
    """检测 MACD 底背离
    遍历 window 日内所有局部低点对，寻找任意有效的底背离信号：
    后低点价格 <= 前低点价格，但 MACD 柱 > 前低点（动能衰减）。
    """
    closes = [k["close"] for k in klines]
    _, _, hist = compute_macd(closes)
    if len(hist) < window:
        return False

    rc = closes[-window:]
    rh = hist[-window:]

    # 找局部低点（包含窗口首尾端点）
    lows = []
    for i in range(1, len(rc) - 1):
        if rc[i] <= rc[i - 1] and rc[i] <= rc[i + 1]:
            lows.append(i)
    # 也检查窗口边界
    if len(rc) >= 2 and rc[0] <= rc[1]:
        lows = [0] + lows
    if len(rc) >= 2 and rc[-1] <= rc[-2] and (not lows or lows[-1] != len(rc) - 1):
        lows.append(len(rc) - 1)

    if len(lows) < 2:
        return False

    # 检查任意低点对：后低点价格更低但 MACD 更高
    for i in range(len(lows)):
        for j in range(i + 1, len(lows)):
            p1, p2 = lows[i], lows[j]
            if rc[p2] <= rc[p1] and rh[p2] > rh[p1]:
                return True
    return False


# ---------------------------------------------------------------------------
# 板块 & 成分股
# ---------------------------------------------------------------------------

def get_sector_list(count=100):
    """获取行业板块列表 (按涨跌幅排序)"""
    params = {
        "pn": 1, "pz": count,
        "po": 1, "np": 1, "fltt": 2, "invt": 2,
        "fid": "f3", "fs": "m:90+t:2+f:!50",
        "fields": "f2,f3,f4,f12,f14",
    }
    try:
        r = _request(CLIST_URL, params, timeout=10)
        diff = r.json().get("data", {}).get("diff", [])
    except Exception:
        return []

    return [
        {
            "code": item.get("f12", ""),
            "name": item.get("f14", ""),
            "change_pct": float(item.get("f3", 0)),
            "price": item.get("f2", "-"),
        }
        for item in diff
        if item.get("f12") and item.get("f14")
    ]


def get_sector_stocks(sector_code, sort_desc=True, count=10):
    """获取板块成分股 (按涨跌幅排序)"""
    params = {
        "pn": 1, "pz": count,
        "po": 1 if sort_desc else 0,
        "np": 1, "fltt": 2, "invt": 2,
        "fid": "f3", "fs": f"b:{sector_code}",
        "fields": "f2,f3,f4,f6,f9,f12,f14,f15,f16",
    }
    try:
        r = _request(CLIST_URL, params, timeout=10)
        diff = r.json().get("data", {}).get("diff", [])
    except Exception:
        return []

    return [
        {
            "code": item.get("f12", ""),
            "name": item.get("f14", ""),
            "price": item.get("f2", "-"),
            "change_pct": float(item.get("f3", 0)) if str(item.get("f3", 0)) != "-" else 0.0,
            "amount": item.get("f6", "-"),
            "pe": item.get("f9", "-"),
            "high": item.get("f15", "-"),
            "low": item.get("f16", "-"),
        }
        for item in diff
        if item.get("f12") and item.get("f14")
    ]


# ---------------------------------------------------------------------------
# 市场指数分析
# ---------------------------------------------------------------------------

def get_index_realtime(secid):
    """获取指数实时数据"""
    params = {
        "secid": secid,
        "fields": "f43,f44,f45,f46,f47,f48,f57,f58,f60,f169,f170,f171",
    }
    try:
        r = _request(STOCK_GET_URL, params, timeout=10)
        d = r.json().get("data", {})
    except Exception:
        return None
    if not d:
        return None
    return {
        "name": d.get("f58", ""),
        "close": d.get("f43", "-"),
        "high": d.get("f44", "-"),
        "low": d.get("f45", "-"),
        "open": d.get("f46", "-"),
        "volume": d.get("f47", 0),
        "amount": d.get("f48", 0),
        "change": d.get("f169", "-"),
        "change_pct": d.get("f170", "-"),
        "amplitude": d.get("f171", "-"),
    }


def analyze_index(secid, name):
    """分析指数技术面 & 量能，给出明日推演"""
    klines = fetch_kline(secid, klt=101, count=70)
    if not klines:
        return {"name": name, "error": "无数据"}

    closes = [k["close"] for k in klines]
    volumes = [k["volume"] for k in klines]

    def ma(data, n):
        if len(data) < n:
            return None
        return sum(data[-n:]) / n

    ma5 = ma(closes, 5)
    ma10 = ma(closes, 10)
    ma20 = ma(closes, 20)
    ma60 = ma(closes, 60)
    current = closes[-1]

    dif, dea, hist = compute_macd(closes)
    macd_dif = dif[-1] if dif else None
    macd_dea = dea[-1] if dea else None
    macd_hist = hist[-1] if hist else None

    # 量能
    vol_5 = ma(volumes, 5)
    vol_20 = ma(volumes, 20)
    vol_today = volumes[-1]
    vol_ratio = round(vol_today / vol_5, 2) if vol_5 and vol_5 > 0 else None

    # 量价配合
    chg_today = klines[-1]["change_pct"]
    if vol_ratio and vol_ratio > 1.2 and chg_today > 0:
        volume_signal = "放量上涨"
    elif vol_ratio and vol_ratio < 0.8 and chg_today < 0:
        volume_signal = "缩量下跌"
    elif vol_ratio and vol_ratio > 1.2 and chg_today < 0:
        volume_signal = "放量下跌(注意风险)"
    elif vol_ratio and vol_ratio < 0.8 and chg_today > 0:
        volume_signal = "缩量上涨(动能不足)"
    else:
        volume_signal = "量能平稳"

    # 支撑 / 压力
    support = round(min(closes[-20:]), 2) if len(closes) >= 20 else round(min(closes), 2)
    resistance = round(max(closes[-20:]), 2) if len(closes) >= 20 else round(max(closes), 2)

    # 综合评分
    bull, bear = 0, 0
    if ma5 and current > ma5: bull += 1
    else: bear += 1
    if ma10 and current > ma10: bull += 1
    else: bear += 1
    if ma20 and current > ma20: bull += 1
    else: bear += 1
    if ma60 and current > ma60: bull += 1
    else: bear += 1
    if macd_dif is not None and macd_dea is not None:
        if macd_dif > macd_dea: bull += 1
        else: bear += 1
    if macd_hist is not None and len(hist) >= 2 and hist[-2] is not None:
        if macd_hist > hist[-2]: bull += 1
        else: bear += 1

    if bull >= 5:
        outlook = "偏多"
        detail = "多数均线之上、MACD偏多"
    elif bear >= 5:
        outlook = "偏空"
        detail = "均线承压、MACD偏空"
    else:
        outlook = "震荡"
        detail = "多空分歧明显"

    return {
        "name": name,
        "current_price": round(current, 2),
        "ma5": round(ma5, 2) if ma5 else None,
        "ma10": round(ma10, 2) if ma10 else None,
        "ma20": round(ma20, 2) if ma20 else None,
        "ma60": round(ma60, 2) if ma60 else None,
        "macd_dif": round(macd_dif, 3) if macd_dif else None,
        "macd_dea": round(macd_dea, 3) if macd_dea else None,
        "macd_hist": round(macd_hist, 3) if macd_hist else None,
        "vol_today": vol_today,
        "vol_5d_avg": round(vol_5) if vol_5 else None,
        "vol_20d_avg": round(vol_20) if vol_20 else None,
        "vol_ratio": vol_ratio,
        "volume_signal": volume_signal,
        "support": support,
        "resistance": resistance,
        "outlook": outlook,
        "outlook_detail": detail,
        "bullish_signals": bull,
        "bearish_signals": bear,
    }


# ---------------------------------------------------------------------------
# 子命令: market-index
# ---------------------------------------------------------------------------

def cmd_market_index(args):
    """大盘指数分析 + 量能总结 + 明日推演"""
    print("分析大盘指数...")

    indices = [
        ("1.000001", "上证指数"),
        ("0.399001", "深证成指"),
        ("0.399006", "创业板指"),
    ]

    realtime = {}
    analysis = {}
    for secid, name in indices:
        rt = get_index_realtime(secid)
        if rt:
            realtime[name] = rt
        a = analyze_index(secid, name)
        if "error" not in a:
            analysis[name] = a

    result = {
        "status": 0,
        "data": {
            "realtime": realtime,
            "analysis": analysis,
            "date": datetime.now().strftime("%Y-%m-%d"),
        },
    }
    _output(result, args)


# ---------------------------------------------------------------------------
# 子命令: sector-macd
# ---------------------------------------------------------------------------

def cmd_sector_macd(args):
    """板块MACD底背离检测 — 扫描各板块成分股的日线MACD底背离"""
    print("获取行业板块列表...")
    sectors = get_sector_list(count=90)
    print(f"共 {len(sectors)} 个行业板块")

    def _check_stock_macd(stock_info):
        """检查单只股票是否MACD底背离"""
        code, name, sector_name = stock_info
        secid = _code_to_secid(code)
        try:
            klines = fetch_kline(secid, klt=101, count=50)
            if len(klines) < 30:
                return None
            if detect_bottom_divergence(klines, window=30):
                return {"code": code, "name": name, "sector": sector_name}
        except Exception:
            pass
        return None

    # 构建扫描列表：每个板块取前10只成分股
    scan_list = []
    sector_map = {}  # sector_name -> sector_info
    for sec in sectors:
        code, name = sec["code"], sec["name"]
        if not code:
            continue
        stocks = get_sector_stocks(code, sort_desc=True, count=10)
        for st in stocks:
            scan_list.append((st["code"], st["name"], name))
        sector_map[name] = sec

    print(f"扫描 {len(scan_list)} 只股票的 MACD 底背离...")

    # 并发扫描
    divergent_stocks = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_check_stock_macd, s): s for s in scan_list}
        done = 0
        for f in as_completed(futures):
            done += 1
            if done % 100 == 0:
                print(f"  进度: {done}/{len(scan_list)}")
            r = f.result()
            if r:
                divergent_stocks.append(r)

    # 按板块分组
    grouped = {}
    for st in divergent_stocks:
        sec_name = st["sector"]
        if sec_name not in grouped:
            sec = sector_map.get(sec_name, {})
            grouped[sec_name] = {
                "sector_name": sec_name,
                "sector_code": sec.get("code", ""),
                "sector_change_pct": sec.get("change_pct", 0),
                "stocks": [],
            }
        grouped[sec_name]["stocks"].append({
            "code": st["code"],
            "name": st["name"],
        })

    result_list = sorted(grouped.values(), key=lambda x: len(x["stocks"]), reverse=True)
    for g in result_list:
        print(f"  + {g['sector_name']} — {len(g['stocks'])} 只底背离")

    result = {
        "status": 0,
        "data": {
            "divergent_sectors": result_list,
            "total_sectors": len(result_list),
            "total_stocks": len(divergent_stocks),
            "scanned": len(scan_list),
            "date": datetime.now().strftime("%Y-%m-%d"),
        },
    }
    _output(result, args)


# ---------------------------------------------------------------------------
# 子命令: weekly-downtrend
# ---------------------------------------------------------------------------

def _code_to_secid(code):
    code = str(code).strip()
    if code.startswith("6"):
        return f"1.{code}"   # 上交所
    elif code.startswith(("0", "3")):
        return f"0.{code}"   # 深交所
    elif code.startswith(("8", "4")):
        return f"0.{code}"   # 北交所(东方财富用0前缀)
    return f"1.{code}"


def _check_weekly_downtrend(stock):
    """检查单只股票是否满足周线下跌趋势 + 30% 跌幅"""
    secid = _code_to_secid(stock["code"])
    try:
        klines = fetch_kline(secid, klt=102, count=30)
        if len(klines) < 12:
            return None
        closes = [k["close"] for k in klines]
        current = closes[-1]
        peak = max(closes)
        if peak <= 0:
            return None
        decline = (current - peak) / peak * 100
        if decline >= -30:
            return None

        # 周线下跌趋势: 近8周高点递降 或 近4周收盘 < MA10
        recent = klines[-8:]
        highs = [k["high"] for k in recent]
        declining_highs = all(
            highs[i] <= highs[i - 1] * 1.02
            for i in range(1, len(highs))
            if highs[i - 1] > 0
        )
        if not declining_highs:
            rc = closes
            if len(rc) >= 10:
                ma10 = sum(rc[-10:]) / 10
                if not all(c <= ma10 for c in rc[-4:]):
                    return None
            else:
                return None

        return {
            "code": stock["code"],
            "name": stock["name"],
            "current_price": round(current, 2),
            "peak_price": round(peak, 2),
            "decline_pct": round(decline, 2),
            "market_cap_yi": round(stock["market_cap"] / 1e8, 1) if stock.get("market_cap") else 0,
        }
    except Exception:
        return None


def cmd_weekly_downtrend(args):
    """周线下跌趋势 + 距高点跌幅30%以上"""
    print("Step 1: 获取A股列表（按市值降序）...")

    all_stocks = []
    for page in range(1, 56):  # 55 pages × 100 = 5500
        params = {
            "pn": page, "pz": 100,
            "po": 1, "np": 1, "fltt": 2, "invt": 2,
            "fid": "f20",  # 按市值降序
            "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
            "fields": "f3,f12,f14,f20",
        }
        try:
            r = _request(CLIST_URL, params, max_retries=3, timeout=15)
            j = r.json()
            diff = j.get("data", {}).get("diff", [])
        except Exception:
            diff = []
        for item in diff:
            code, name = item.get("f12", ""), item.get("f14", "")
            if not code or not name:
                continue
            if "ST" in name or "退" in name:
                continue
            cap = float(item.get("f20", 0) or 0)
            all_stocks.append({"code": code, "name": name, "market_cap": cap})
        if len(diff) < 100:
            break

    print(f"共 {len(all_stocks)} 只股票")

    min_cap = (args.market_cap_min or 30) * 1e8
    candidates = [s for s in all_stocks if s["market_cap"] >= min_cap]
    print(f"市值>={args.market_cap_min or 30}亿: {len(candidates)} 只")

    print("Step 2: 并发扫描周线趋势 (最多10线程)...")
    results = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_check_weekly_downtrend, s): s for s in candidates}
        done = 0
        for f in as_completed(futures):
            done += 1
            if done % 200 == 0:
                print(f"  进度: {done}/{len(candidates)}")
            r = f.result()
            if r:
                results.append(r)

    results.sort(key=lambda x: x["decline_pct"])
    print(f"扫描 {len(candidates)} 只, 发现 {len(results)} 只符合条件")

    result = {
        "status": 0,
        "data": {
            "stocks": results[:100],
            "total": len(results),
            "scanned": len(candidates),
            "date": datetime.now().strftime("%Y-%m-%d"),
        },
    }
    _output(result, args)


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------

def _output(result, args):
    fmt = getattr(args, "format", "json")
    if fmt == "json" or getattr(args, "json", False):
        out = json.dumps(result, ensure_ascii=False)
        odir = getattr(args, "output_dir", None)
        if odir:
            os.makedirs(odir, exist_ok=True)
            tag = getattr(args, "command", "result")
            fname = f"tech_{tag}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
            with open(os.path.join(odir, fname), "w") as f:
                f.write(out)
        print(out)
    else:
        _print_table(result)


def _print_table(result):
    data = result.get("data", {})

    if "analysis" in data:
        for name, a in data["analysis"].items():
            print(f"\n=== {name} ===")
            print(f"  当前: {a.get('current_price')}  "
                  f"MA5/10/20/60: {a.get('ma5')}/{a.get('ma10')}/{a.get('ma20')}/{a.get('ma60')}")
            print(f"  MACD: DIF={a.get('macd_dif')} DEA={a.get('macd_dea')} 柱={a.get('macd_hist')}")
            print(f"  量能: 量比{a.get('vol_ratio')} {a.get('volume_signal')}")
            print(f"  支撑/压力: {a.get('support')}/{a.get('resistance')}")
            print(f"  明日推演: {a.get('outlook')} — {a.get('outlook_detail')}")

    if "divergent_sectors" in data:
        print(f"\nMACD底背离: {data.get('total_sectors', 0)} 个板块, "
              f"{data.get('total_stocks', 0)} 只股票")
        for s in data["divergent_sectors"]:
            print(f"\n  【{s['sector_name']}】{len(s.get('stocks', []))} 只")
            for st in s.get("stocks", []):
                print(f"    {st.get('name', '')}({st.get('code', '')})")

    if "stocks" in data:
        print(f"\n周线下跌趋势+30%跌幅: {data['total']} 只")
        for s in data["stocks"][:30]:
            print(f"  {s['name']}({s['code']}) 现价:{s['current_price']} "
                  f"高点:{s['peak_price']} 跌幅:{s['decline_pct']}% 市值:{s['market_cap_yi']}亿")


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="技术分析工具")
    sub = parser.add_subparsers(dest="command")

    p1 = sub.add_parser("market-index", help="大盘指数分析及量能总结")
    p1.add_argument("--format", "-f", choices=["table", "json"], default="json")
    p1.add_argument("--output-dir", "-o")

    p2 = sub.add_parser("sector-macd", help="板块MACD底背离检测")
    p2.add_argument("--format", "-f", choices=["table", "json"], default="json")
    p2.add_argument("--output-dir", "-o")

    p3 = sub.add_parser("weekly-downtrend", help="周线下跌趋势+30%%跌幅筛选")
    p3.add_argument("--market-cap-min", type=float, default=50, help="最小市值(亿)")
    p3.add_argument("--format", "-f", choices=["table", "json"], default="json")
    p3.add_argument("--output-dir", "-o")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)

    cmds = {
        "market-index": cmd_market_index,
        "sector-macd": cmd_sector_macd,
        "weekly-downtrend": cmd_weekly_downtrend,
    }
    cmds[args.command](args)


if __name__ == "__main__":
    main()
