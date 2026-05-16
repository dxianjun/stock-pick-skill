#!/usr/bin/env python3
"""
A 股智能选股引擎 — 自建数据源（baostock + 东方财富 datacenter API）
对标东方财富妙想 mx_select_stock，无需 API Key。

数据源:
  - 行情/估值: baostock（无需代理，直连上海证券交易所数据）
  - 财务指标: 东方财富 datacenter-web API（无需代理）
  - 板块分类: baostock 行业分类
  - 全市场扫描: baostock query_all_stock + 批量 query_history_k_data_plus

用法:
  python stock_screen.py screen --keyword "市盈率小于20且ROE大于15%"
  python stock_screen.py screen --pe-max 20 --pb-max 3 --roe-min 15
  python stock_screen.py board --industry "半导体"
  python stock_screen.py quote --codes 600519,000858
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------

# 东方财富 datacenter API（无需代理，直连可用）
DC_BASE = "https://datacenter-web.eastmoney.com/api/data/v1/get"

# baostock 列名映射
BS_FIELD_MAP = {
    "date": "日期",
    "open": "今开",
    "close": "最新价",
    "preclose": "昨收",
    "pctChg": "涨跌幅",
    "peTTM": "市盈率-动态",
    "pbMRQ": "市净率",
    "psTTM": "市销率",
    "turn": "换手率",
    "volume": "成交量",
    "amount": "成交额",
}


# ---------------------------------------------------------------------------
# 数据获取层 — baostock
# ---------------------------------------------------------------------------

def _ensure_baostock():
    try:
        import baostock as bs
        return bs
    except ImportError:
        print("错误: 未安装 baostock，请执行: pip install baostock", file=sys.stderr)
        sys.exit(1)


def _code_to_bs(code: str) -> str:
    """纯数字代码转 baostock 格式: 600519 → sh.600519, 000858 → sz.000858
    注意: 北交所(8xxxxx/4xxxxx) baostock 不支持，返回 None"""
    code = code.strip().replace("sh.", "").replace("sz.", "").replace("bj.", "")
    if code.startswith("6"):
        return f"sh.{code}"
    if code.startswith(("0", "3")):
        return f"sz.{code}"
    # 北交所(8xxxxx/4xxxxx)或其他非主板代码，baostock 不支持
    return None


def _bs_to_code(bs_code: str) -> str:
    """baostock 代码转纯数字: sh.600519 → 600519"""
    return bs_code.split(".")[-1] if "." in bs_code else bs_code


def _get_latest_trade_date() -> str:
    """获取最近可用的交易日（baostock 数据 T+1 延迟，默认用昨天）"""
    target = datetime.now() - timedelta(days=1)
    # 跳过周末
    while target.weekday() >= 5:
        target -= timedelta(days=1)
    return target.strftime("%Y-%m-%d")


def fetch_all_stocks_with_quote(bs, trade_date: str = None) -> pd.DataFrame:
    """
    获取全市场 A 股行情（含 PE/PB）。
    策略：先获取全部股票列表，再批量获取最近交易日的 K 线数据。
    注意：逐只查询，全市场约 5000 只，耗时约 3-5 分钟。
    """
    if not trade_date:
        trade_date = _get_latest_trade_date()

    print(f"正在获取 {trade_date} 全市场行情数据...")

    # 获取全部 A 股代码
    rs = bs.query_all_stock(day=trade_date)
    all_stocks = []
    while (rs.error_code == '0') and rs.next():
        row = rs.get_row_data()
        code = row[0]
        # 只保留沪深 A 股（排除指数、基金、债券、北交所等）
        if code.startswith(('sh.6', 'sz.0', 'sz.3')) and len(code) == 9:
            status = row[1] if len(row) > 1 else '1'
            if status == '1':
                all_stocks.append({
                    "代码": _bs_to_code(code),
                    "名称": row[2] if len(row) > 2 else "",
                    "bs_code": code,
                })

    print(f"共 {len(all_stocks)} 只 A 股，正在获取行情...")

    # 批量获取行情数据
    results = []
    total = len(all_stocks)
    batch_size = 100
    failed = 0

    for i in range(0, total, batch_size):
        batch = all_stocks[i:i + batch_size]
        for stock in batch:
            try:
                rs = bs.query_history_k_data_plus(
                    stock["bs_code"],
                    "date,code,close,preclose,pctChg,peTTM,pbMRQ,psTTM,turn,volume,amount",
                    start_date=trade_date,
                    end_date=trade_date,
                    frequency="d",
                )
                while (rs.error_code == '0') and rs.next():
                    row_data = rs.get_row_data()
                    if row_data and row_data[2]:  # close price exists
                        mapped = {"代码": _bs_to_code(row_data[1]), "名称": stock["名称"]}
                        raw_fields = ["date", "code", "close", "preclose", "pctChg",
                                      "peTTM", "pbMRQ", "psTTM", "turn", "volume", "amount"]
                        for j, field in enumerate(raw_fields):
                            if field in BS_FIELD_MAP and j < len(row_data):
                                mapped[BS_FIELD_MAP[field]] = row_data[j]
                        results.append(mapped)
            except Exception as exc:
                failed += 1
                if failed <= 3:
                    print(f"  获取 {stock.get('名称', '')} 行情失败: {exc}", file=sys.stderr)

        # 进度（每 500 只或完成时报告）
        done = min(i + batch_size, total)
        pct = done * 100 // total
        if (i > 0 and i % 500 == 0) or done == total:
            print(f"  进度: {done}/{total} ({pct}%)")

        # 限速
        if i > 0 and i % 200 == 0:
            time.sleep(0.5)

    df = pd.DataFrame(results)

    # 转数值列
    numeric_cols = ["最新价", "昨收", "涨跌幅", "市盈率-动态", "市净率", "市销率", "换手率", "成交量", "成交额"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    # 计算市值（简化估算：总市值 = 股价 * 总股本，此处用 PE 反推或跳过精确市值）
    # baostock 没有直接提供总市值字段，通过东方财富 datacenter 补充

    print(f"获取到 {len(df)} 只股票行情数据" +
          (f"，{failed} 只获取失败" if failed else ""))
    return df


def fetch_quote_for_codes(bs, codes: list, trade_date: str = None) -> pd.DataFrame:
    """获取指定代码的个股行情（含总市值估算）"""
    if not trade_date:
        trade_date = _get_latest_trade_date()

    results = []
    skipped = 0
    for code in codes:
        bs_code = _code_to_bs(code)
        if bs_code is None:
            skipped += 1
            continue
        try:
            rs = bs.query_history_k_data_plus(
                bs_code,
                "date,code,close,preclose,pctChg,peTTM,pbMRQ,psTTM,turn,volume,amount",
                start_date=trade_date,
                end_date=trade_date,
                frequency="d",
            )
            while (rs.error_code == '0') and rs.next():
                row_data = rs.get_row_data()
                if row_data and row_data[2]:
                    mapped = {"代码": _bs_to_code(row_data[1])}
                    raw_fields = ["date", "code", "close", "preclose", "pctChg",
                                  "peTTM", "pbMRQ", "psTTM", "turn", "volume", "amount"]
                    for j, field in enumerate(raw_fields):
                        if field in BS_FIELD_MAP and j < len(row_data):
                            mapped[BS_FIELD_MAP[field]] = row_data[j]

                    # 获取总股本以计算市值
                    total_share = _get_total_share(bs, bs_code)
                    if total_share and mapped.get("最新价"):
                        try:
                            price = float(mapped["最新价"])
                            mapped["总市值"] = price * total_share
                        except (ValueError, TypeError):
                            pass

                    results.append(mapped)
        except Exception:
            pass

    df = pd.DataFrame(results)
    numeric_cols = ["最新价", "昨收", "涨跌幅", "市盈率-动态", "市净率", "市销率", "换手率", "总市值"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if skipped:
        print(f"  跳过 {skipped} 只非沪深 A 股（北交所等不支持）")
    return df


def _get_total_share(bs, bs_code: str) -> float | None:
    """从 baostock 获取最新总股本"""
    try:
        year = datetime.now().year
        # 查最近几个季度，优先查最新
        for y in [year, year - 1]:
            for q in [4, 3]:
                rs = bs.query_profit_data(code=bs_code, year=y, quarter=q)
                while (rs.error_code == '0') and rs.next():
                    row = rs.get_row_data()
                    fields = rs.fields
                    for i, f in enumerate(fields):
                        if f == "totalShare" and i < len(row) and row[i]:
                            val = float(row[i])
                            if val > 0:
                                return val
    except Exception:
        pass
    return None


def fetch_stocks_by_industry(bs, industry_name: str) -> pd.DataFrame:
    """通过行业分类查询成分股"""
    rs = bs.query_stock_industry()
    data = []
    while (rs.error_code == '0') and rs.next():
        row = rs.get_row_data()
        if industry_name in str(row):
            data.append({
                "代码": _bs_to_code(row[1]),
                "名称": row[2],
                "行业": row[3],
            })
    return pd.DataFrame(data)


# ---------------------------------------------------------------------------
# 数据获取层 — 东方财富 datacenter API
# ---------------------------------------------------------------------------

def _dc_request(params: dict, max_retries: int = 2) -> dict:
    """请求东方财富 datacenter API（直连，无需代理），带重试"""
    s = requests.Session()
    s.trust_env = False
    s.headers.update({
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        'Referer': 'https://data.eastmoney.com/',
    })
    params.update({'source': 'WEB', 'client': 'WEB'})
    for attempt in range(max_retries + 1):
        try:
            r = s.get(DC_BASE, params=params, timeout=15)
            return r.json()
        except Exception as e:
            if attempt < max_retries:
                time.sleep(1)
                continue
            print(f"东方财富 API 请求失败(重试{max_retries}次): {e}", file=sys.stderr)
            return {}


def fetch_financial_batch(codes: list = None, page_size: int = 500) -> pd.DataFrame:
    """从东方财富 datacenter 批量获取最新财务数据（ROE、EPS 等），自动翻页"""
    results = []
    page = 1

    while True:
        params = {
            'reportName': 'RPT_LICO_FN_CPD',
            'columns': 'SECURITY_CODE,SECURITY_NAME_ABBR,WEIGHTAVG_ROE,BASIC_EPS,BPS,XSMLL,TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,DATATYPE,REPORTDATE,QDATE',
            'filter': '(SECURITY_TYPE_CODE in ("058001001","058001008"))(ISNEW="1")',
            'pageNumber': page,
            'pageSize': page_size,
            'sortColumns': 'SECURITY_CODE',
            'sortTypes': 1,
        }
        data = _dc_request(params)
        if not data.get('success') or not data.get('result', {}).get('data'):
            break

        page_data = data['result']['data']
        total_pages = data['result'].get('pages', 1)

        for item in page_data:
            results.append({
                "代码": item.get("SECURITY_CODE", ""),
                "名称": item.get("SECURITY_NAME_ABBR", ""),
                "ROE": item.get("WEIGHTAVG_ROE"),
                "EPS": item.get("BASIC_EPS"),
                "BPS": item.get("BPS"),
                "销售毛利率": item.get("XSMLL"),
                "营收": item.get("TOTAL_OPERATE_INCOME"),
                "净利润": item.get("PARENT_NETPROFIT"),
                "报告期": item.get("QDATE", ""),
            })

        print(f"  财务数据: 第{page}/{total_pages}页, 累计{len(results)}只")

        if page >= total_pages:
            break
        page += 1

    df = pd.DataFrame(results)
    numeric_cols = ["ROE", "EPS", "BPS", "销售毛利率", "营收", "净利润"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


# ---------------------------------------------------------------------------
# 自然语言解析
# ---------------------------------------------------------------------------

FIELD_ALIASES = {
    "市盈率": "市盈率-动态", "PE": "市盈率-动态", "pe": "市盈率-动态",
    "市净率": "市净率", "PB": "市净率", "pb": "市净率",
    "最新价": "最新价", "股价": "最新价", "收盘价": "最新价",
    "涨跌幅": "涨跌幅", "涨幅": "涨跌幅", "跌幅": "涨跌幅",
    "换手率": "换手率", "市销率": "市销率", "PS": "市销率",
    "市值": "总市值", "总市值": "总市值",
}


def parse_keyword(keyword: str) -> list[dict]:
    """解析自然语言选股条件"""
    conditions = []

    parts = re.split(r'，|,|；|;|并且|且|and|AND', keyword)

    for part in parts:
        part = part.strip()
        if not part:
            continue

        # "X在A到B之间"
        m = re.search(
            r'(市盈率|PE|pe|市净率|PB|pb|最新价|股价|涨跌幅|涨幅|换手率|市销率|PS|ROE|roe|净资产收益率)'
            r'在\s*(\d+\.?\d*)\s*[-~到至]\s*(\d+\.?\d*)',
            part
        )
        if m:
            name = m.group(1)
            if name in ("ROE", "roe", "净资产收益率"):
                conditions.append({"field": "ROE", "op": ">=", "value": float(m.group(2))})
                conditions.append({"field": "ROE", "op": "<=", "value": float(m.group(3))})
            else:
                field = FIELD_ALIASES.get(name, name)
                conditions.append({"field": field, "op": ">=", "value": float(m.group(2))})
                conditions.append({"field": field, "op": "<=", "value": float(m.group(3))})
            continue

        # "X小于N"
        m = re.search(
            r'(市盈率|PE|pe|市净率|PB|pb|最新价|股价|涨跌幅|涨幅|换手率|市销率|PS|ROE|roe|净资产收益率)'
            r'(?:小于|不超过|低于|不足|<|＜)\s*(\d+\.?\d*)\s*%?',
            part
        )
        if m:
            name = m.group(1)
            if name in ("ROE", "roe", "净资产收益率"):
                conditions.append({"field": "ROE", "op": "<=", "value": float(m.group(2))})
            else:
                field = FIELD_ALIASES.get(name, name)
                conditions.append({"field": field, "op": "<=", "value": float(m.group(2))})
            continue

        # "X大于N"
        m = re.search(
            r'(市盈率|PE|pe|市净率|PB|pb|最新价|股价|涨跌幅|涨幅|换手率|市销率|PS|ROE|roe|净资产收益率)'
            r'(?:大于|超过|高于|超过|>|＞)\s*(\d+\.?\d*)\s*%?',
            part
        )
        if m:
            name = m.group(1)
            if name in ("ROE", "roe", "净资产收益率"):
                conditions.append({"field": "ROE", "op": ">=", "value": float(m.group(2))})
            else:
                field = FIELD_ALIASES.get(name, name)
                conditions.append({"field": field, "op": ">=", "value": float(m.group(2))})
            continue

        # 预设策略
        if "低估值" in part:
            conditions.extend([
                {"field": "市盈率-动态", "op": ">", "value": 0},
                {"field": "市盈率-动态", "op": "<", "value": 20},
                {"field": "市净率", "op": ">", "value": 0},
                {"field": "市净率", "op": "<", "value": 2},
            ])
        if "高ROE" in part or "高roe" in part:
            conditions.append({"field": "ROE", "op": ">=", "value": 15})
        if "小盘" in part or "小市值" in part:
            conditions.extend([
                {"field": "总市值", "op": ">", "value": 0},
                {"field": "总市值", "op": "<=", "value": 100e8},  # 100 亿以下
            ])
        if "低价" in part:
            conditions.extend([
                {"field": "最新价", "op": ">", "value": 0},
                {"field": "最新价", "op": "<", "value": 10},
            ])
        if "涨停" in part:
            conditions.append({"field": "涨跌幅", "op": ">=", "value": 9.5})
        if "跌停" in part:
            conditions.append({"field": "涨跌幅", "op": "<=", "value": -9.5})

    return conditions


# ---------------------------------------------------------------------------
# 筛选逻辑
# ---------------------------------------------------------------------------

def apply_conditions(df: pd.DataFrame, conditions: list[dict]) -> pd.DataFrame:
    """对 DataFrame 应用筛选条件"""
    result = df.copy()

    for cond in conditions:
        field = cond["field"]
        if field not in result.columns:
            print(f"警告: 列 '{field}' 不存在，跳过", file=sys.stderr)
            continue

        result[field] = pd.to_numeric(result[field], errors="coerce")
        op, val = cond["op"], cond["value"]

        if op == ">=":
            result = result[result[field] >= val]
        elif op == "<=":
            result = result[result[field] <= val]
        elif op == ">":
            result = result[result[field] > val]
        elif op == "<":
            result = result[result[field] < val]

    return result


# ---------------------------------------------------------------------------
# 输出格式化
# ---------------------------------------------------------------------------

DEFAULT_COLUMNS = [
    {"key": "代码", "title": "股票代码"},
    {"key": "名称", "title": "股票简称"},
    {"key": "最新价", "title": "最新价(元)", "unit": "元"},
    {"key": "涨跌幅", "title": "涨跌幅(%)", "unit": "%", "redGreenAble": True},
    {"key": "市盈率-动态", "title": "市盈率(动态)"},
    {"key": "市净率", "title": "市净率"},
    {"key": "总市值", "title": "总市值(亿)", "unit": "亿"},
    {"key": "换手率", "title": "换手率(%)", "unit": "%"},
    {"key": "市销率", "title": "市销率"},
    {"key": "ROE", "title": "ROE(%)", "unit": "%"},
    {"key": "EPS", "title": "每股收益"},
    {"key": "销售毛利率", "title": "销售毛利率(%)", "unit": "%"},
]


def format_output(result_df: pd.DataFrame, fmt: str = "table", output_dir: str = None) -> dict:
    """格式化输出结果，对标妙想 mx_select_stock 格式"""
    total = len(result_df)
    available_cols = [c for c in DEFAULT_COLUMNS if c["key"] in result_df.columns]
    col_keys = [c["key"] for c in available_cols]

    # 向量化构建 dataList，避免 iterrows
    data_list = []
    for record in result_df[col_keys].to_dict("records"):
        item = {}
        for key in col_keys:
            val = record[key]
            if pd.notna(val):
                item[key] = round(val, 4) if isinstance(val, float) else str(val)
            else:
                item[key] = ""
        data_list.append(item)

    output = {
        "status": 0,
        "message": "ok",
        "data": {
            "resultType": 2000,
            "result": {
                "columns": available_cols,
                "dataList": data_list,
                "total": total,
            },
        },
    }

    # 终端表格
    if fmt in ("table", "all"):
        display_cols = ["代码", "名称", "最新价", "涨跌幅", "市盈率-动态", "市净率", "总市值", "换手率"]
        display_cols = [c for c in display_cols if c in result_df.columns]
        if display_cols and total > 0:
            print(f"\n筛选结果共 {total} 只股票：\n")
            with pd.option_context('display.max_columns', None,
                                   'display.width', 200,
                                   'display.max_colwidth', 12):
                display_df = result_df[display_cols].copy()
                if "总市值" in display_df.columns:
                    display_df["总市值(亿)"] = display_df["总市值"].apply(
                        lambda x: f"{x/1e8:.1f}" if pd.notna(x) and x > 0 else "-"
                    )
                    display_df = display_df.drop(columns=["总市值"])
                print(display_df.to_string(index=False))
                print()

    # CSV
    if fmt in ("csv", "all") and output_dir:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_path = Path(output_dir) / f"stock_screen_{ts}.csv"
        result_df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        print(f"CSV 已保存: {csv_path}")

    # JSON
    if fmt in ("json", "all") and output_dir:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        json_path = Path(output_dir) / f"stock_screen_{ts}.json"
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(output, f, ensure_ascii=False, indent=2)
        print(f"JSON 已保存: {json_path}")

    return output


# ---------------------------------------------------------------------------
# CLI 子命令
# ---------------------------------------------------------------------------

def cmd_screen(args):
    """
    两阶段选股:
      Stage 1 — datacenter API 批量获取财务数据（5510只/12页），按 ROE 等条件快速筛选
      Stage 2 — 对筛选后的少量股票用 baostock 逐个获取 PE/PB/行情，按行情条件筛选
    """
    conditions = []

    # 自然语言解析
    if args.keyword:
        conditions = parse_keyword(args.keyword)
        if not conditions:
            print(f"无法解析选股条件: '{args.keyword}'", file=sys.stderr)
            sys.exit(1)
        print(f"解析条件: {json.dumps(conditions, ensure_ascii=False)}")

    # 精确参数
    if args.pe_min is not None:
        conditions.append({"field": "市盈率-动态", "op": ">=", "value": float(args.pe_min)})
    if args.pe_max is not None:
        conditions.append({"field": "市盈率-动态", "op": "<=", "value": float(args.pe_max)})
    if args.pb_min is not None:
        conditions.append({"field": "市净率", "op": ">=", "value": float(args.pb_min)})
    if args.pb_max is not None:
        conditions.append({"field": "市净率", "op": "<=", "value": float(args.pb_max)})
    if args.price_min is not None:
        conditions.append({"field": "最新价", "op": ">=", "value": float(args.price_min)})
    if args.price_max is not None:
        conditions.append({"field": "最新价", "op": "<=", "value": float(args.price_max)})
    if args.turnover_min is not None:
        conditions.append({"field": "换手率", "op": ">=", "value": float(args.turnover_min)})
    if args.chg_min is not None:
        conditions.append({"field": "涨跌幅", "op": ">=", "value": float(args.chg_min)})
    if args.chg_max is not None:
        conditions.append({"field": "涨跌幅", "op": "<=", "value": float(args.chg_max)})
    if args.roe_min is not None:
        conditions.append({"field": "ROE", "op": ">=", "value": float(args.roe_min)})
    if args.market_cap_min is not None:
        conditions.append({"field": "总市值", "op": ">=", "value": float(args.market_cap_min) * 1e8})
    if args.market_cap_max is not None:
        conditions.append({"field": "总市值", "op": "<=", "value": float(args.market_cap_max) * 1e8})

    if not conditions:
        print("错误: 请提供至少一个筛选条件", file=sys.stderr)
        sys.exit(1)

    # 分离条件类型
    financial_conditions = [c for c in conditions if c["field"] == "ROE"]
    quote_conditions = [c for c in conditions if c["field"] != "ROE"]
    _financial_filter_empty = False

    # ---- Stage 1: datacenter API 批量获取财务数据 ----
    has_financial_filter = len(financial_conditions) > 0
    if has_financial_filter:
        print("Stage 1: 获取全市场财务数据...")
        fin_df = fetch_financial_batch()
        print(f"获取到 {len(fin_df)} 只股票的财务数据")

        fin_df["ROE"] = pd.to_numeric(fin_df["ROE"], errors="coerce")
        for c in financial_conditions:
            if c["op"] == ">=":
                fin_df = fin_df[fin_df["ROE"] >= c["value"]]
            elif c["op"] == "<=":
                fin_df = fin_df[fin_df["ROE"] <= c["value"]]

        print(f"财务筛选后剩余 {len(fin_df)} 只")
        candidate_codes = fin_df["代码"].tolist()
        if not candidate_codes:
            # 财务筛选后无结果，直接返回空
            print("财务筛选无匹配，跳过行情查询")
            df = pd.DataFrame()
            _financial_filter_empty = True
    else:
        candidate_codes = None

    # ---- Stage 2: baostock 获取 PE/PB/行情 ----
    has_quote_filter = len(quote_conditions) > 0
    df = pd.DataFrame()  # 默认空，避免未绑定
    if _financial_filter_empty:
        # 财务筛选无结果，跳过行情查询
        pass
    elif candidate_codes is not None and len(candidate_codes) > 0:
        # 有财务筛选结果，查询候选股行情
        print("Stage 2: 获取行情/估值数据...")
        bs = _ensure_baostock()
        lg = bs.login()
        if lg.error_code != '0':
            print(f"baostock 登录失败: {lg.error_msg}", file=sys.stderr)
            sys.exit(1)

        try:
            max_candidates = getattr(args, "max_candidates", 500) or 500
            codes_to_query = candidate_codes[:max_candidates]
            if len(candidate_codes) > max_candidates:
                print(f"注意: 财务筛选后 {len(candidate_codes)} 只，仅查询前 {max_candidates} 只的行情")
            print(f"正在获取 {len(codes_to_query)} 只股票的行情...")

            df = fetch_quote_for_codes(bs, codes_to_query, args.trade_date)
            print(f"获取到 {len(df)} 只股票行情")

            if quote_conditions and not df.empty:
                df = apply_conditions(df, quote_conditions)

            # 合并财务数据（保留行情的名称，补充财务指标）
            if not df.empty:
                # 名称优先用 datacenter 的（更准确）
                if "名称_x" in df.columns:
                    df = df.rename(columns={"名称_x": "名称"})
                if "名称" not in df.columns or df["名称"].isna().all():
                    df = df.merge(fin_df[["代码", "名称", "ROE", "EPS", "销售毛利率", "报告期"]], on="代码", how="left", suffixes=("", "_fin"))
                else:
                    fin_cols = [c for c in ["ROE", "EPS", "销售毛利率", "报告期"] if c in fin_df.columns]
                    df = df.merge(fin_df[["代码"] + fin_cols], on="代码", how="left")
        finally:
            bs.logout()
    elif candidate_codes is None:
        # 没有财务条件，只有行情条件，需全市场扫描
        print("Stage 2: 获取行情/估值数据...")
        bs = _ensure_baostock()
        lg = bs.login()
        if lg.error_code != '0':
            print(f"baostock 登录失败: {lg.error_msg}", file=sys.stderr)
            sys.exit(1)

        try:
            print("无财务预筛选，将进行全市场行情扫描（可能较慢）...")
            df = fetch_all_stocks_with_quote(bs, args.trade_date)
            if quote_conditions:
                df = apply_conditions(df, quote_conditions)
        finally:
            bs.logout()

    # 排序
    sort_col = args.sort_by if args.sort_by in df.columns else None
    if sort_col:
        ascending = args.sort_order == "asc"
        df[sort_col] = pd.to_numeric(df[sort_col], errors="coerce")
        df = df.sort_values(sort_col, ascending=ascending, na_position='last')

    if args.limit:
        df = df.head(args.limit)

    if df.empty:
        print("未找到符合条件的股票。")
        print("提示: 可尝试放宽条件或使用东方财富妙想 AI 选股。")
        return {"status": 0, "message": "no results", "data": {"result": {"total": 0, "dataList": []}}}

    output_dir = args.output_dir or os.path.join(os.path.dirname(__file__), "output")
    os.makedirs(output_dir, exist_ok=True)
    return format_output(df, fmt=args.format, output_dir=output_dir)


def cmd_board(args):
    """板块成分股查询"""
    if args.industry:
        print(f"正在查询行业 [{args.industry}] 成分股...")
        bs = _ensure_baostock()
        bs.login()
        try:
            df = fetch_stocks_by_industry(bs, args.industry)
        finally:
            bs.logout()
    else:
        print("当前仅支持行业板块查询（--industry）。概念板块查询需要代理网络。")
        print("提示: 使用 --industry \"行业名\" 查询，如 --industry \"银行\"")
        return {"status": 0, "message": "unsupported", "data": {"result": {"total": 0, "dataList": []}}}

    if df.empty:
        print("未找到该行业成分股，请检查行业名称。")
        return {"status": 0, "message": "no results", "data": {"result": {"total": 0, "dataList": []}}}

    print(f"\n共 {len(df)} 只成分股：\n")
    pd.set_option('display.max_columns', None)
    pd.set_option('display.width', 200)
    display_cols = [c for c in ["代码", "名称", "行业"] if c in df.columns]
    print(df.head(50)[display_cols].to_string(index=False))

    output_dir = args.output_dir or os.path.join(os.path.dirname(__file__), "output")
    os.makedirs(output_dir, exist_ok=True)
    return format_output(df, fmt=args.format or "table", output_dir=output_dir)


def cmd_quote(args):
    """个股行情查询"""
    bs = _ensure_baostock()
    lg = bs.login()
    if lg.error_code != '0':
        print(f"baostock 登录失败: {lg.error_msg}", file=sys.stderr)
        sys.exit(1)

    try:
        codes = [c.strip() for c in args.codes.split(",")]
        df = fetch_quote_for_codes(bs, codes)

        if df.empty:
            print(f"未找到股票: {codes}")
            return {"status": 0, "message": "no results", "data": {"result": {"total": 0, "dataList": []}}}

        print(f"\n{len(df)} 只股票行情：\n")
        pd.set_option('display.max_columns', None)
        pd.set_option('display.width', 200)
        print(df.to_string(index=False))

        output_dir = args.output_dir or os.path.join(os.path.dirname(__file__), "output")
        os.makedirs(output_dir, exist_ok=True)
        return format_output(df, fmt="table", output_dir=output_dir)
    finally:
        bs.logout()


# ---------------------------------------------------------------------------
# 用户策略配置
# ---------------------------------------------------------------------------

def _load_strategy(path: str) -> dict:
    """加载策略配置文件（支持 YAML 和 JSON）"""
    p = Path(path)
    if not p.exists():
        print(f"错误: 策略文件不存在: {path}", file=sys.stderr)
        sys.exit(1)

    content = p.read_text(encoding="utf-8")

    if p.suffix in (".yaml", ".yml"):
        try:
            import yaml
            return yaml.safe_load(content)
        except ImportError:
            print("错误: 解析 YAML 需要 PyYAML，请执行: pip install pyyaml", file=sys.stderr)
            sys.exit(1)
    elif p.suffix == ".json":
        return json.loads(content)
    else:
        # 尝试 YAML 优先，回退 JSON
        try:
            import yaml
            return yaml.safe_load(content)
        except Exception:
            return json.loads(content)


# 策略条件到 argparse 参数的映射
_STRATEGY_PARAM_MAP = {
    "pe_min": ("--pe-min", float),
    "pe_max": ("--pe-max", float),
    "pb_min": ("--pb-min", float),
    "pb_max": ("--pb-max", float),
    "price_min": ("--price-min", float),
    "price_max": ("--price-max", float),
    "turnover_min": ("--turnover-min", float),
    "chg_min": ("--chg-min", float),
    "chg_max": ("--chg-max", float),
    "roe_min": ("--roe-min", float),
    "market_cap_min": ("--market-cap-min", float),
    "market_cap_max": ("--market-cap-max", float),
}


def cmd_strategy(args):
    """基于用户策略配置文件选股"""
    config = _load_strategy(args.config)

    name = config.get("name", args.config)
    desc = config.get("description", "")
    print(f"执行策略: {name}")
    if desc:
        print(f"策略描述: {desc}")

    # 从配置构建筛选条件
    conditions = config.get("conditions", {})
    keyword = conditions.get("keyword")

    # 构建 Namespace 模拟 screen 参数
    screen_args = argparse.Namespace(
        command="screen",
        keyword=keyword,
        pe_min=None, pe_max=None,
        pb_min=None, pb_max=None,
        price_min=None, price_max=None,
        turnover_min=None,
        chg_min=None, chg_max=None,
        roe_min=None,
        market_cap_min=None, market_cap_max=None,
        sort_by=config.get("sort", {}).get("by", "市盈率-动态"),
        sort_order=config.get("sort", {}).get("order", "asc"),
        limit=config.get("limit", 50),
        trade_date=args.trade_date,
        format=args.format,
        output_dir=args.output_dir,
    )

    # 映射 YAML 条件到 CLI 参数
    for yaml_key, (cli_flag, type_fn) in _STRATEGY_PARAM_MAP.items():
        val = conditions.get(yaml_key)
        if val is not None:
            setattr(screen_args, yaml_key, type_fn(val))

    # 命令行覆盖
    for yaml_key, (cli_flag, type_fn) in _STRATEGY_PARAM_MAP.items():
        override = getattr(args, yaml_key, None)
        if override is not None:
            setattr(screen_args, yaml_key, override)

    if args.limit:
        screen_args.limit = args.limit
    if args.sort_by:
        screen_args.sort_by = args.sort_by
    if args.sort_order:
        screen_args.sort_order = args.sort_order

    return cmd_screen(screen_args)


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="A 股智能选股引擎 (baostock + 东方财富)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python stock_screen.py screen --keyword "市盈率小于20且ROE大于15%"
  python stock_screen.py screen --pe-max 20 --pb-max 3 --roe-min 15
  python stock_screen.py screen --keyword "低估值高ROE"
  python stock_screen.py board --industry "银行"
  python stock_screen.py quote --codes 600519,000858
  python stock_screen.py strategy --config my_strategy.yaml
        """
    )
    subparsers = parser.add_subparsers(dest="command")

    # screen
    sp = subparsers.add_parser("screen", help="条件选股")
    sp.add_argument("--keyword", "-k", help="自然语言选股条件")
    sp.add_argument("--pe-min", type=float, help="市盈率最小值")
    sp.add_argument("--pe-max", type=float, help="市盈率最大值")
    sp.add_argument("--pb-min", type=float, help="市净率最小值")
    sp.add_argument("--pb-max", type=float, help="市净率最大值")
    sp.add_argument("--price-min", type=float, help="最低价")
    sp.add_argument("--price-max", type=float, help="最高价")
    sp.add_argument("--turnover-min", type=float, help="最低换手率(%%)")
    sp.add_argument("--chg-min", type=float, help="最低涨跌幅(%%)")
    sp.add_argument("--chg-max", type=float, help="最高涨跌幅(%%)")
    sp.add_argument("--roe-min", type=float, help="最低ROE(%%)")
    sp.add_argument("--market-cap-min", type=float, help="总市值最小值(亿元)")
    sp.add_argument("--market-cap-max", type=float, help="总市值最大值(亿元)")
    sp.add_argument("--sort-by", default="市盈率-动态", help="排序字段")
    sp.add_argument("--sort-order", choices=["asc", "desc"], default="asc", help="排序方向")
    sp.add_argument("--limit", type=int, default=50, help="返回数量限制")
    sp.add_argument("--max-candidates", type=int, default=500, help="财务筛选后最大行情查询数")
    sp.add_argument("--trade-date", help="交易日期 YYYY-MM-DD（默认最近交易日）")
    sp.add_argument("--format", "-f", choices=["table", "json", "csv", "all"], default="table")
    sp.add_argument("--output-dir", "-o", help="输出目录")

    # board
    bp = subparsers.add_parser("board", help="板块成分股查询")
    bp.add_argument("--industry", help="行业板块名称")
    bp.add_argument("--concept", help="概念板块名称(需代理)")
    bp.add_argument("--format", "-f", choices=["table", "json", "csv", "all"], default="table")
    bp.add_argument("--output-dir", "-o", help="输出目录")

    # quote
    qp = subparsers.add_parser("quote", help="个股行情查询")
    qp.add_argument("--codes", required=True, help="股票代码，逗号分隔")
    qp.add_argument("--output-dir", "-o", help="输出目录")

    # strategy
    tp = subparsers.add_parser("strategy", help="从策略配置文件选股")
    tp.add_argument("--config", "-c", required=True, help="策略配置文件路径（YAML/JSON）")
    tp.add_argument("--trade-date", help="交易日期 YYYY-MM-DD")
    tp.add_argument("--format", "-f", choices=["table", "json", "csv", "all"], default="table")
    tp.add_argument("--output-dir", "-o", help="输出目录")
    # 命令行覆盖参数
    tp.add_argument("--limit", type=int, help="覆盖策略中的返回数量")
    tp.add_argument("--sort-by", help="覆盖策略中的排序字段")
    tp.add_argument("--sort-order", choices=["asc", "desc"], help="覆盖策略中的排序方向")
    tp.add_argument("--pe-min", type=float, help="覆盖策略中的市盈率最小值")
    tp.add_argument("--pe-max", type=float, help="覆盖策略中的市盈率最大值")
    tp.add_argument("--pb-min", type=float, help="覆盖策略中的市净率最小值")
    tp.add_argument("--pb-max", type=float, help="覆盖策略中的市净率最大值")
    tp.add_argument("--roe-min", type=float, help="覆盖策略中的最低ROE")
    tp.add_argument("--market-cap-min", type=float, help="覆盖策略中的市值最小值(亿)")
    tp.add_argument("--market-cap-max", type=float, help="覆盖策略中的市值最大值(亿)")
    tp.add_argument("--price-min", type=float, help="覆盖策略中的最低价")
    tp.add_argument("--price-max", type=float, help="覆盖策略中的最高价")
    tp.add_argument("--turnover-min", type=float, help="覆盖策略中的最低换手率(%%)")
    tp.add_argument("--chg-min", type=float, help="覆盖策略中的最低涨跌幅(%%)")
    tp.add_argument("--chg-max", type=float, help="覆盖策略中的最高涨跌幅(%%)")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)

    {"screen": cmd_screen, "board": cmd_board, "quote": cmd_quote,
     "strategy": cmd_strategy}[args.command](args)


if __name__ == "__main__":
    main()
