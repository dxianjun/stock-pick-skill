#!/usr/bin/env python3
"""
A 股实时行情查询 CLI — 新浪财经数据源

数据源: http://hq.sinajs.cn (需要 Referer 头, GBK 编码)
免费、无需 API Key、支持批量查询。

用法:
  python sina_quote.py quote --codes sh600519,sz000858
  python sina_quote.py quote --codes sh600519 --format json
"""

import argparse
import json
import re
import sys
from datetime import datetime

import requests

SINA_URL = "http://hq.sinajs.cn"
SINA_HEADERS = {
    "Referer": "https://finance.sina.com.cn",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
}


def _code_to_sina(code: str) -> str:
    """将股票代码转换为新浪格式: 600519 → sh600519, 000858 → sz000858
    也处理已有 sh/sz 前缀的输入: sh600519 → sh600519"""
    code = code.strip()
    # 已有正确前缀则直接返回
    if code.startswith(("sh", "sz", "bj")) and len(code) == 8:
        return code
    # 去掉可能的前缀
    code = code.replace("sh.", "").replace("sz.", "").replace("bj.", "")
    if code.startswith("6"):
        return f"sh{code}"
    elif code.startswith(("0", "3")):
        return f"sz{code}"
    elif code.startswith("8") or code.startswith("4"):
        return f"bj{code}"
    return f"sh{code}"


def fetch_realtime(codes: list[str]) -> list[dict]:
    """从新浪财经获取实时行情

    Args:
        codes: 代码列表，支持 sh600519 或 600519 格式
    Returns:
        每只股票的行情字典列表
    """
    sina_codes = [_code_to_sina(c) for c in codes]

    try:
        s = requests.Session()
        s.trust_env = False
        s.headers.update(SINA_HEADERS)
        # 手动拼 URL，避免 requests 把逗号编码为 %2C
        url = f"{SINA_URL}/list={','.join(sina_codes)}"
        r = s.get(url, timeout=10)
        r.encoding = "gbk"
    except Exception as e:
        print(f"新浪行情请求失败: {e}", file=sys.stderr)
        return []

    results = []
    for line in r.text.strip().split("\n"):
        parsed = _parse_sina_line(line)
        if parsed:
            results.append(parsed)

    return results


def _parse_sina_line(line: str) -> dict | None:
    """解析新浪行情返回的单行数据

    格式: var hq_str_sh600519="贵州茅台,1680.00,1685.00,1690.50,...(33 fields)";
    字段: 0=名称, 1=今开, 2=昨收, 3=当前价, 4=最高, 5=最低, 6=买一价, 7=卖一价,
          8=成交量(股), 9=成交额, 10-19=五档买量/价, 20-29=五档卖量/价,
          30=日期, 31=时间, 32=状态
    """
    match = re.match(r'var hq_str_(\w+)="(.*)"', line.strip())
    if not match:
        return None

    code_prefix = match.group(1)  # e.g. "sh600519"
    data_str = match.group(2)
    if not data_str:
        return None

    fields = data_str.split(",")
    if len(fields) < 32:
        return None

    try:
        current_price = float(fields[3]) if fields[3] else 0
        yesterday_close = float(fields[2]) if fields[2] else 0
        change = current_price - yesterday_close
        change_pct = round(change / yesterday_close * 100, 2) if yesterday_close else 0
    except (ValueError, ZeroDivisionError):
        current_price = 0
        change = 0
        change_pct = 0

    return {
        "代码": code_prefix[2:],  # 去掉 sh/sz 前缀
        "名称": fields[0],
        "今开": fields[1],
        "昨收": fields[2],
        "当前价": fields[3],
        "最高价": fields[4],
        "最低价": fields[5],
        "涨跌额": round(change, 2),
        "涨跌幅": change_pct,
        "成交量(股)": fields[8],
        "成交额": fields[9],
        "日期": fields[30] if len(fields) > 30 else "",
        "时间": fields[31] if len(fields) > 31 else "",
        "状态": fields[32] if len(fields) > 32 else "",
    }


def cmd_quote(args):
    """实时行情查询"""
    codes = [c.strip() for c in args.codes.split(",")]
    results = fetch_realtime(codes)

    if not results:
        print("未获取到行情数据。")
        return {"status": -1, "message": "无数据"}

    # 终端输出
    if args.format in ("table", None):
        print(f"\n实时行情（{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}）：\n")
        print(f"{'代码':>8} {'名称':<10} {'当前价':>10} {'涨跌幅':>8} {'成交量':>12} {'成交额':>14}")
        print("-" * 70)
        for r in results:
            vol = r.get("成交量(股)", "0")
            try:
                vol_str = f"{int(vol) // 100:>10}手"
            except (ValueError, TypeError):
                vol_str = str(vol)
            amt = r.get("成交额", "0")
            try:
                amt_val = float(amt)
                if amt_val > 1e8:
                    amt_str = f"{amt_val / 1e8:.1f}亿"
                elif amt_val > 1e4:
                    amt_str = f"{amt_val / 1e4:.1f}万"
                else:
                    amt_str = f"{amt_val:.0f}"
            except (ValueError, TypeError):
                amt_str = str(amt)
            print(f"{r['代码']:>8} {r['名称']:<10} {r['当前价']:>10} {r['涨跌幅']:>7.2f}% {vol_str:>12} {amt_str:>14}")
        print()

    # JSON 输出
    if args.format == "json":
        output = {
            "status": 0,
            "message": "ok",
            "data": {
                "resultType": 1000,
                "result": {
                    "total": len(results),
                    "dataList": results,
                },
            },
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return output

    return {"status": 0, "data": {"result": {"total": len(results), "dataList": results}}}


def main():
    parser = argparse.ArgumentParser(description="A 股实时行情查询 (新浪财经)")
    subparsers = parser.add_subparsers(dest="command")

    q = subparsers.add_parser("quote", help="实时行情查询")
    q.add_argument("--codes", required=True, help="股票代码，逗号分隔 (sh600519 或 600519)")
    q.add_argument("--format", "-f", choices=["table", "json"], default="table")

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)

    cmd_quote(args)


if __name__ == "__main__":
    main()
