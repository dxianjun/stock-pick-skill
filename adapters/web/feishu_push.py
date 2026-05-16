"""
飞书消息推送工具 — web app 和 feishu handler 共用

环境变量:
  FEISHU_APP_ID       — 飞书应用 ID
  FEISHU_APP_SECRET   — 飞书应用 Secret
  FEISHU_DEFAULT_CHAT_ID — 默认推送群聊 ID
"""

import json
import os
import sys
import threading

try:
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import (
        CreateMessageRequest,
        CreateMessageRequestBody,
    )
except ImportError:
    lark = None

# ---------------------------------------------------------------------------
# 飞书客户端（线程安全）
# ---------------------------------------------------------------------------

_client = None
_client_lock = threading.Lock()


def _get_client() -> "lark.Client":
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:  # double-check
                if lark is None:
                    raise RuntimeError("请安装依赖: pip install lark-oapi")
                app_id = os.environ.get("FEISHU_APP_ID", "")
                app_secret = os.environ.get("FEISHU_APP_SECRET", "")
                if not app_id or not app_secret:
                    raise RuntimeError("请设置环境变量 FEISHU_APP_ID 和 FEISHU_APP_SECRET")
                _client = lark.Client.builder() \
                    .app_id(app_id) \
                    .app_secret(app_secret) \
                    .build()
    return _client


def get_default_chat_id() -> str:
    return os.environ.get("FEISHU_DEFAULT_CHAT_ID", "")


# ---------------------------------------------------------------------------
# 消息推送
# ---------------------------------------------------------------------------

def push_card_message(chat_id: str, card_json: str) -> bool:
    """向飞书群聊推送交互式卡片消息

    Args:
        chat_id: 目标群聊 ID
        card_json: 飞书卡片 JSON 字符串
    Returns:
        True 成功，False 失败
    """
    try:
        client = _get_client()
        req = CreateMessageRequest.builder() \
            .receive_id_type("chat_id") \
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("interactive")
                .content(card_json)
                .build()
            ).build()
        resp = client.im.v1.message.create(req)
        if resp.success():
            return True
        print(f"飞书推送失败: {resp.code} {resp.msg}", file=sys.stderr)
        return False
    except Exception as e:
        print(f"飞书推送异常: {e}", file=sys.stderr)
        return False


def push_text_message(chat_id: str, text: str) -> bool:
    """向飞书群聊推送纯文本消息"""
    content = json.dumps({"text": text}, ensure_ascii=False)
    try:
        client = _get_client()
        req = CreateMessageRequest.builder() \
            .receive_id_type("chat_id") \
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("text")
                .content(content)
                .build()
            ).build()
        resp = client.im.v1.message.create(req)
        return resp.success()
    except Exception as e:
        print(f"飞书推送异常: {e}", file=sys.stderr)
        return False


# ---------------------------------------------------------------------------
# 卡片构建
# ---------------------------------------------------------------------------

def build_strategy_card(result: dict, strategy_name: str) -> str:
    """策略选股结果 → 飞书卡片"""
    data = result.get("data", {}).get("result", {})
    stocks = data.get("dataList", [])
    total = data.get("total", 0)

    if not stocks:
        return json.dumps({
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": f"策略: {strategy_name}"}, "template": "orange"},
            "elements": [{"tag": "div", "text": {"tag": "plain_text", "content": "未找到符合条件的股票"}}]
        }, ensure_ascii=False)

    rows = []
    for s in stocks[:20]:
        name = s.get("名称", "")
        code = s.get("代码", "")
        price = s.get("最新价", "-")
        chg = s.get("涨跌幅", "-")
        pe = s.get("市盈率-动态", "-")
        rows.append(f"{name}({code}) 价:{price} 涨跌:{chg}% PE:{pe}")

    return json.dumps({
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": f"策略: {strategy_name} ({total}只)"}, "template": "blue"},
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md", "content": "```\n" + "\n".join(rows) + "\n```"}}
        ]
    }, ensure_ascii=False)


def build_alert_card(stock_name: str, stock_code: str, rule_msg: str,
                     current_price: str, change_pct: float) -> str:
    """盯盘提醒 → 飞书卡片"""
    return json.dumps({
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": "盯盘提醒"}, "template": "red"},
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md", "content":
                f"**{stock_name}**({stock_code})\n"
                f"当前价: **{current_price}**  涨跌幅: **{change_pct:.2f}%**\n\n"
                f"> {rule_msg}"}},
        ]
    }, ensure_ascii=False)


def build_report_card(report: dict) -> str:
    """收盘复盘报告 → 飞书卡片（增强版）"""
    date = report.get("date", "")
    elements = []

    def _md(text):
        return {"tag": "div", "text": {"tag": "lark_md", "content": text}}

    def _divider():
        return {"tag": "hr"}

    # ── 一、大盘量能分析 + 明日推演 ──
    analysis = report.get("market_indices", {}).get("analysis", {})
    if analysis:
        lines = [f"**一、大盘指数分析 ({date})**\n"]
        for idx_name, a in analysis.items():
            lines.append(f"**{idx_name}** {a.get('current_price', '-')}")
            ma_parts = []
            for n in (5, 10, 20, 60):
                v = a.get(f"ma{n}")
                if v is not None:
                    ma_parts.append(f"MA{n}:{v}")
            if ma_parts:
                lines.append("  " + " | ".join(ma_parts))
            vol_r = a.get("vol_ratio")
            if vol_r is not None:
                lines.append(f"  量比:{vol_r} {a.get('volume_signal', '')}")
            lines.append(f"  支撑:{a.get('support', '-')} 压力:{a.get('resistance', '-')}")
            lines.append(f"  **明日推演: {a.get('outlook', '-')}** — {a.get('outlook_detail', '')}")
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 市场涨跌分布 ──
    summary = report.get("market_summary", {})
    if summary:
        lines = [
            f"**市场涨跌分布**\n",
            f"上涨: **{summary.get('advance_count', '-')}**  "
            f"下跌: **{summary.get('decline_count', '-')}**  "
            f"共: {summary.get('total', '-')}",
            f"涨停: **{summary.get('limit_up_count', '-')}**  "
            f"跌停: **{summary.get('limit_down_count', '-')}**",
        ]
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 二、板块涨幅前5 + 成分股 ──
    sector_top = report.get("sector_top5", [])
    if sector_top:
        lines = ["**二、板块涨幅前5**\n"]
        for i, sec in enumerate(sector_top, 1):
            lines.append(f"{i}. **{sec.get('板块名称', '')}** +{sec.get('涨跌幅', 0):.2f}%")
            for st in sec.get("涨幅前10", [])[:10]:
                lines.append(f"   {st.get('名称', '')}({st.get('代码', '')}) "
                             f"{st.get('涨跌幅', 0):.2f}% 价:{st.get('最新价', '-')}")
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 三、板块跌幅前5 + 成分股 ──
    sector_bot = report.get("sector_bottom5", [])
    if sector_bot:
        lines = ["**三、板块跌幅前5**\n"]
        for i, sec in enumerate(sector_bot, 1):
            lines.append(f"{i}. **{sec.get('板块名称', '')}** {sec.get('涨跌幅', 0):.2f}%")
            for st in sec.get("跌幅前10", [])[:10]:
                lines.append(f"   {st.get('名称', '')}({st.get('代码', '')}) "
                             f"{st.get('涨跌幅', 0):.2f}% 价:{st.get('最新价', '-')}")
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 四、个股涨幅前10 / 跌幅前10 ──
    gainers = report.get("top_gainers", [])[:10]
    losers = report.get("top_losers", [])[:10]
    if gainers or losers:
        lines = ["**四、个股涨跌榜**"]
        if gainers:
            lines.append("\n**涨幅前10:**")
            for g in gainers:
                lines.append(f"  {g.get('名称', '')}({g.get('代码', '')}) "
                             f"{g.get('涨跌幅', 0):.2f}% 价:{g.get('最新价', '-')}")
        if losers:
            lines.append("\n**跌幅前10:**")
            for l in losers:
                lines.append(f"  {l.get('名称', '')}({l.get('代码', '')}) "
                             f"{l.get('涨跌幅', 0):.2f}% 价:{l.get('最新价', '-')}")
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 五、MACD底背离板块 ──
    macd = report.get("macd_divergence", {})
    div_sectors = macd.get("divergent_sectors", [])
    if div_sectors:
        total_stocks = macd.get("total_stocks", 0)
        lines = [f"**五、板块日线MACD底背离 ({len(div_sectors)}个板块, {total_stocks}只)**\n"]
        for sec in div_sectors:
            sec_chg = sec.get('sector_change_pct', 0)
            chg_str = f" 板块涨跌:{sec_chg:.2f}%" if sec_chg else ""
            lines.append(f"**{sec.get('sector_name', '')}**{chg_str} "
                         f"({len(sec.get('stocks', []))}只)")
            for st in sec.get("stocks", [])[:10]:
                name = st.get('name', '') or st.get('名称', '')
                code = st.get('code', '') or st.get('代码', '')
                chg = st.get('change_pct', '')
                if chg != '':
                    lines.append(f"   {name}({code}) {chg:.2f}%")
                else:
                    lines.append(f"   {name}({code})")
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 六、周线下跌趋势 + 30%跌幅 ──
    wt = report.get("weekly_downtrend", {})
    wt_stocks = wt.get("stocks", [])
    if wt_stocks:
        lines = [f"**六、周线下跌趋势 (>30%跌幅, {wt.get('total', 0)}只)**\n"]
        for st in wt_stocks[:20]:
            lines.append(f"  {st.get('name', '')}({st.get('code', '')}) "
                         f"现价:{st.get('current_price', '-')} "
                         f"高点:{st.get('peak_price', '-')} "
                         f"**{st.get('decline_pct', 0):.1f}%** "
                         f"市值:{st.get('market_cap_yi', '-')}亿")
        elements.append(_md("\n".join(lines)))
        elements.append(_divider())

    # ── 七、策略选股结果 ──
    strategies = report.get("strategy_results", {})
    if strategies:
        lines = ["**七、策略选股结果**\n"]
        for name, data in strategies.items():
            lines.append(f"**{data.get('strategy_name', name)}**: {data.get('total', 0)}只")
            for s in data.get("top_5", []):
                lines.append(f"   {s.get('名称', '')}({s.get('代码', '')}) "
                             f"PE:{s.get('市盈率-动态', '-')} "
                             f"涨跌:{s.get('涨跌幅', '-')}%")
        elements.append(_md("\n".join(lines)))

    if not elements:
        elements.append(_md("报告内容为空"))

    return json.dumps({
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": f"收盘复盘报告 {date}"},
                   "template": "turquoise"},
        "elements": elements,
    }, ensure_ascii=False)
