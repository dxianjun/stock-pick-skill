#!/usr/bin/env python3
"""
A 股金融数据查询 CLI — baostock + 东方财富 datacenter API

用法:
  python query.py quote --code 600519
  python query.py financial --code 600519
  python query.py valuation --code 600519
  python query.py sectors --type industry --search "银行"
"""

import argparse
import json
import sys

import pandas as pd
import requests


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _ensure_baostock():
    try:
        import baostock as bs
        return bs
    except ImportError:
        print("错误: 未安装 baostock，请执行: pip install baostock", file=sys.stderr)
        sys.exit(1)


def _code_to_bs(code: str) -> str:
    code = code.strip().replace("sh.", "").replace("sz.", "")
    return f"sh.{code}" if code.startswith("6") else f"sz.{code}"


def _latest_trade_date():
    from datetime import datetime, timedelta
    target = datetime.now() - timedelta(days=1)
    # 跳过周末，最多回退7天（覆盖长假）
    for _ in range(7):
        if target.weekday() < 5:
            return target.strftime("%Y-%m-%d")
        target -= timedelta(days=1)
    return target.strftime("%Y-%m-%d")


DC_BASE = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def _dc_request(params: dict) -> dict:
    s = requests.Session()
    s.trust_env = False
    s.headers.update({
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        'Referer': 'https://data.eastmoney.com/',
    })
    params.update({'source': 'WEB', 'client': 'WEB'})
    try:
        r = s.get(DC_BASE, params=params, timeout=15)
        return r.json()
    except Exception as e:
        print(f"东方财富 API 请求失败: {e}", file=sys.stderr)
        return {}


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------

def cmd_quote(args):
    """查询个股行情（baostock）"""
    bs = _ensure_baostock()
    lg = bs.login()
    if lg.error_code != '0':
        print(f"baostock 登录失败: {lg.error_msg}", file=sys.stderr)
        sys.exit(1)
    try:
        trade_date = _latest_trade_date()
        bs_code = _code_to_bs(args.code)
        rs = bs.query_history_k_data_plus(
            bs_code,
            "date,code,open,high,low,close,preclose,pctChg,peTTM,pbMRQ,psTTM,turn,volume,amount",
            start_date=trade_date, end_date=trade_date, frequency="d",
        )
        data = []
        while (rs.error_code == '0') and rs.next():
            data.append(rs.get_row_data())
        if not data:
            print(f"未找到 {args.code} 的行情数据。")
            return

        row = data[0]
        fields = {
            "日期": row[0], "代码": row[1].split(".")[-1],
            "今开": row[2], "最高": row[3], "最低": row[4],
            "最新价": row[5], "昨收": row[6], "涨跌幅": row[7],
            "市盈率-动态": row[8], "市净率": row[9], "市销率": row[10],
            "换手率": row[11], "成交量": row[12], "成交额": row[13],
        }

        # 获取名称
        rs2 = bs.query_stock_basic(code_name="")
        name = args.code
        while (rs2.error_code == '0') and rs2.next():
            r = rs2.get_row_data()
            if r[0] == bs_code:
                name = r[1]
                break

        print(f"\n=== {name} ({fields['代码']}) 行情 ({fields['日期']}) ===\n")
        display = [
            ("最新价", "元"), ("涨跌幅", "%"), ("昨收", "元"),
            ("今开", "元"), ("最高", "元"), ("最低", "元"),
            ("成交量", "手"), ("成交额", "元"), ("换手率", "%"),
            ("市盈率-动态", ""), ("市净率", ""), ("市销率", ""),
        ]
        for fname, unit in display:
            val = fields.get(fname, "-")
            if val and val != "-":
                print(f"  {fname}: {val}{unit}")

        if args.json:
            print("\n--- JSON ---")
            print(json.dumps(fields, ensure_ascii=False, indent=2))
    finally:
        bs.logout()


def cmd_financial(args):
    """查询个股财务指标（东方财富 datacenter）"""
    code = args.code.strip()

    params = {
        'reportName': 'RPT_LICO_FN_CPD',
        'columns': 'SECURITY_CODE,SECURITY_NAME_ABBR,QDATE,DATATYPE,WEIGHTAVG_ROE,BASIC_EPS,BPS,XSMLL,TOTAL_OPERATE_INCOME,PARENT_NETPROFIT,SJLTZ,YSTZ,MGJYXJJE',
        'filter': f'(SECURITY_CODE="{code}")',
        'pageNumber': 1,
        'pageSize': args.periods,
        'sortColumns': 'REPORTDATE',
        'sortTypes': -1,
    }
    data = _dc_request(params)

    if not data.get('success') or not data.get('result', {}).get('data'):
        print(f"未找到 {code} 的财务数据。")
        return

    rows = data['result']['data']
    print(f"\n=== {rows[0].get('SECURITY_NAME_ABBR', code)} ({code}) 财务指标（近 {len(rows)} 期）===\n")

    display_rows = []
    for item in rows:
        display_rows.append({
            "报告期": item.get("QDATE", ""),
            "类型": item.get("DATATYPE", ""),
            "ROE(%)": item.get("WEIGHTAVG_ROE"),
            "EPS": item.get("BASIC_EPS"),
            "每股净资产": item.get("BPS"),
            "销售毛利率(%)": item.get("XSMLL"),
            "营收(亿)": round(item["TOTAL_OPERATE_INCOME"] / 1e8, 2) if item.get("TOTAL_OPERATE_INCOME") else None,
            "净利润(亿)": round(item["PARENT_NETPROFIT"] / 1e8, 2) if item.get("PARENT_NETPROFIT") else None,
            "净利增速(%)": item.get("SJLTZ"),
            "营收增速(%)": item.get("YSTZ"),
        })

    df = pd.DataFrame(display_rows)
    pd.set_option('display.max_columns', None)
    pd.set_option('display.width', 300)
    print(df.to_string(index=False))

    if args.json:
        print("\n--- JSON ---")
        print(json.dumps(display_rows, ensure_ascii=False, indent=2))


def cmd_valuation(args):
    """查询个股估值指标（baostock + datacenter）"""
    bs = _ensure_baostock()
    lg = bs.login()
    if lg.error_code != '0':
        print(f"baostock 登录失败: {lg.error_msg}", file=sys.stderr)
        sys.exit(1)
    try:
        trade_date = _latest_trade_date()
        bs_code = _code_to_bs(args.code)
        rs = bs.query_history_k_data_plus(
            bs_code,
            "date,close,peTTM,pbMRQ,psTTM",
            start_date=trade_date, end_date=trade_date, frequency="d",
        )
        data = []
        while (rs.error_code == '0') and rs.next():
            data.append(rs.get_row_data())
        if not data:
            print(f"未找到 {args.code}")
            return

        row = data[0]
        close = float(row[1]) if row[1] else 0
        pe = float(row[2]) if row[2] else 0
        pb = float(row[3]) if row[3] else 0
        ps = float(row[4]) if row[4] else 0

        # 从 datacenter 获取 BPS、市值相关
        params = {
            'reportName': 'RPT_LICO_FN_CPD',
            'columns': 'SECURITY_NAME_ABBR,BPS,WEIGHTAVG_ROE',
            'filter': f'(SECURITY_CODE="{args.code}")(ISNEW="1")',
            'pageNumber': 1, 'pageSize': 1,
        }
        dc_data = _dc_request(params)
        name = args.code
        bps = roe = None
        if dc_data.get('result', {}).get('data'):
            item = dc_data['result']['data'][0]
            name = item.get("SECURITY_NAME_ABBR", args.code)
            bps = item.get("BPS")
            roe = item.get("WEIGHTAVG_ROE")

        print(f"\n=== {name} ({args.code}) 估值指标 ===\n")
        print(f"  PE(动态): {pe:.2f}" if pe else "  PE(动态): -")
        print(f"  PB: {pb:.2f}" if pb else "  PB: -")
        print(f"  PS: {ps:.2f}" if ps else "  PS: -")
        if bps:
            print(f"  每股净资产: {bps:.2f}")
        if roe:
            print(f"  ROE: {roe:.2f}%")
        if close and bps:
            # 用 PB 和 BPS 估算市值 = PB × BPS × 总股本，但我们没有总股本
            # 用 PE 和 EPS 估算更直接
            print(f"  最新价: {close:.2f}")

        if args.json:
            result = {"代码": args.code, "名称": name, "PE": pe, "PB": pb, "PS": ps,
                      "每股净资产": bps, "ROE": roe, "最新价": close}
            print("\n--- JSON ---")
            print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        bs.logout()


def cmd_sectors(args):
    """查询行业板块列表（baostock 行业分类）"""
    bs = _ensure_baostock()
    lg = bs.login()
    if lg.error_code != '0':
        print(f"baostock 登录失败: {lg.error_msg}", file=sys.stderr)
        sys.exit(1)
    try:
        rs = bs.query_stock_industry()
        data = []
        while (rs.error_code == '0') and rs.next():
            row = rs.get_row_data()
            data.append({
                "代码": row[1].split(".")[-1] if len(row) > 1 else "",
                "名称": row[2] if len(row) > 2 else "",
                "行业": row[3] if len(row) > 3 else "",
            })
    finally:
        bs.logout()

    df = pd.DataFrame(data)
    if df.empty:
        print("未获取到行业数据。")
        return

    # 搜索过滤
    if args.search:
        keyword = args.search
        df = df[df.apply(lambda r: keyword in str(r.values), axis=1)]

    # 获取唯一行业列表
    if args.type == "industry":
        industries = df["行业"].dropna().unique()
        industries = sorted(set(industries))
        print(f"\n共 {len(industries)} 个行业分类：\n")
        for i, ind in enumerate(industries[:args.limit]):
            count = len(df[df["行业"] == ind])
            print(f"  {i+1:3d}. {ind} ({count} 只)")
    elif args.type == "concept":
        print("概念板块查询暂不可用（需要代理网络访问东方财富 API）。")
        print("可用 --type industry 查询行业分类。")


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="A 股金融数据查询 (baostock + 东方财富)",
    )
    subparsers = parser.add_subparsers(dest="command")

    q = subparsers.add_parser("quote", help="个股行情")
    q.add_argument("--code", required=True, help="股票代码")
    q.add_argument("--json", action="store_true")

    f = subparsers.add_parser("financial", help="个股财务指标")
    f.add_argument("--code", required=True, help="股票代码")
    f.add_argument("--periods", type=int, default=4)
    f.add_argument("--json", action="store_true")

    v = subparsers.add_parser("valuation", help="个股估值指标")
    v.add_argument("--code", required=True, help="股票代码")
    v.add_argument("--json", action="store_true")

    s = subparsers.add_parser("sectors", help="板块列表")
    s.add_argument("--type", required=True, choices=["industry", "concept"])
    s.add_argument("--search", help="搜索关键词")
    s.add_argument("--limit", type=int, default=50)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)

    {"quote": cmd_quote, "financial": cmd_financial,
     "valuation": cmd_valuation, "sectors": cmd_sectors}[args.command](args)


if __name__ == "__main__":
    main()
