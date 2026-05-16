"""
飞书机器人选股消息处理器

通过飞书事件订阅接收消息，解析自然语言选股指令，
调用选股引擎，返回飞书消息卡片。

部署方式: 作为独立服务运行，配合飞书事件订阅回调。
依赖: pip install fastapi uvicorn lark-oapi
"""

import asyncio
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# 选股引擎路径
SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "skills"
STOCK_SCREEN = SCRIPTS_DIR / "select-stock" / "scripts" / "stock_screen.py"
QUERY_SCRIPT = SCRIPTS_DIR / "financial-data" / "scripts" / "query.py"

try:
    from fastapi import FastAPI, Request
    from lark_oapi.api.im.v1 import (
        CreateMessageRequest,
        CreateMessageRequestBody,
    )
    import lark_oapi as lark
except ImportError:
    print("请安装依赖: pip install fastapi uvicorn lark-oapi", file=sys.stderr)
    sys.exit(1)

app = FastAPI(title="Stock Pick Feishu Bot")

# 飞书应用配置
FEISHU_APP_ID = os.environ.get("FEISHU_APP_ID", "")
FEISHU_APP_SECRET = os.environ.get("FEISHU_APP_SECRET", "")
FEISHU_VERIFICATION_TOKEN = os.environ.get("FEISHU_VERIFICATION_TOKEN", "")
DEV_MODE = os.environ.get("FEISHU_DEV_MODE", "").lower() in ("1", "true", "yes")

# 启动时警告：未配置 token 且非开发模式将拒绝请求
if not FEISHU_VERIFICATION_TOKEN and not DEV_MODE:
    print("错误: FEISHU_VERIFICATION_TOKEN 未设置且非开发模式，webhook 将拒绝所有请求！", file=sys.stderr)
elif not FEISHU_VERIFICATION_TOKEN:
    print("警告: 开发模式下 FEISHU_VERIFICATION_TOKEN 未设置，webhook 接受所有请求！", file=sys.stderr)

# 延迟初始化 lark client
_client = None

# 输入验证：关键词最大长度 + 字符白名单
KEYWORD_MAX_LEN = 200
CODE_PATTERN = re.compile(r"^\d{6}$")


def _get_client() -> lark.Client:
    global _client
    if _client is None:
        if not FEISHU_APP_ID or not FEISHU_APP_SECRET:
            raise RuntimeError("请设置环境变量 FEISHU_APP_ID 和 FEISHU_APP_SECRET")
        _client = lark.Client.builder() \
            .app_id(FEISHU_APP_ID) \
            .app_secret(FEISHU_APP_SECRET) \
            .build()
    return _client


def _verify_token(body: dict) -> bool:
    """验证飞书事件回调 token — 无 token 且非开发模式则拒绝"""
    if not FEISHU_VERIFICATION_TOKEN:
        return DEV_MODE  # 仅开发模式放行
    return body.get("token") == FEISHU_VERIFICATION_TOKEN


def _parse_result(stdout: str, output_dir: str) -> dict:
    """从输出目录或 stdout 解析 JSON 结果"""
    files = sorted(glob.glob(os.path.join(output_dir, "stock_screen_*.json")))
    if files:
        with open(files[-1]) as f:
            return json.load(f)
    for line in reversed(stdout.strip().split("\n")):
        line = line.strip()
        if line.startswith("{") and '"status"' in line:
            return json.loads(line)
    return {"status": -1, "message": "无结果"}


async def run_stock_screen(keyword: str) -> dict:
    """调用选股引擎（异步，不阻塞事件循环）"""
    output_dir = tempfile.mkdtemp(prefix="stock_")
    cmd = [sys.executable, str(STOCK_SCREEN), "screen",
           "--keyword", keyword, "--format", "json", "--limit", "20",
           "--output-dir", output_dir]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
        return _parse_result(stdout.decode("utf-8", errors="replace"), output_dir)
    except json.JSONDecodeError:
        return {"status": -1, "message": "结果解析失败"}
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        return {"status": -1, "message": "查询超时"}
    except Exception as e:
        return {"status": -1, "message": str(e)}
    finally:
        shutil.rmtree(output_dir, ignore_errors=True)


async def run_quote(code: str) -> dict:
    """调用行情查询（异步）"""
    output_dir = tempfile.mkdtemp(prefix="stock_")
    cmd = [sys.executable, str(STOCK_SCREEN), "quote",
           "--codes", code, "--output-dir", output_dir]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
        return _parse_result(stdout.decode("utf-8", errors="replace"), output_dir)
    except json.JSONDecodeError:
        return {"status": -1, "message": "结果解析失败"}
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except Exception:
            pass
        return {"status": -1, "message": "查询超时"}
    except Exception as e:
        return {"status": -1, "message": str(e)}
    finally:
        shutil.rmtree(output_dir, ignore_errors=True)


def format_card(data: dict) -> str:
    """格式化飞书消息卡片 JSON"""
    if data.get("status") != 0 or not data.get("data", {}).get("result", {}).get("dataList"):
        return json.dumps({
            "config": {"wide_screen_mode": True},
            "header": {"title": {"tag": "plain_text", "content": "选股结果"}, "template": "red"},
            "elements": [{"tag": "div", "text": {"tag": "plain_text", "content": "未找到符合条件的股票，请调整条件后重试。"}}]
        }, ensure_ascii=False)

    result = data["data"]["result"]
    stocks = result["dataList"][:20]

    rows = []
    for s in stocks:
        name = s.get("名称", "")
        code = s.get("代码", "")
        price = s.get("最新价", "-")
        chg = s.get("涨跌幅", "-")
        pe = s.get("市盈率-动态", "-")
        rows.append(f"{name}({code}) 现价:{price} 涨跌:{chg}% PE:{pe}")

    return json.dumps({
        "config": {"wide_screen_mode": True},
        "header": {"title": {"tag": "plain_text", "content": f"筛选结果 ({result['total']} 只)"}, "template": "blue"},
        "elements": [
            {"tag": "div", "text": {"tag": "lark_md", "content": "```\n" + "\n".join(rows) + "\n```"}}
        ]
    }, ensure_ascii=False)


@app.post("/webhook")
async def handle_message(request: Request):
    """飞书事件回调处理"""
    body = await request.json()

    # URL 验证
    if body.get("type") == "url_verification":
        challenge = body.get("challenge", "")
        if FEISHU_VERIFICATION_TOKEN and body.get("token") != FEISHU_VERIFICATION_TOKEN:
            return {"error": "invalid token"}
        return {"challenge": challenge}

    # Token 验证
    if not _verify_token(body):
        return {"error": "invalid token"}

    # 事件处理
    event = body.get("event", {})
    msg = event.get("message", {})
    if not msg:
        return {"ok": True}

    content = json.loads(msg.get("content", "{}"))
    text = content.get("text", "").strip()
    chat_id = msg.get("chat_id", "")
    msg_type = msg.get("message_type", "")

    if msg_type != "text" or not text:
        return {"ok": True}

    # 解析指令（带输入验证）
    if "选股" in text or "筛选" in text:
        keyword = text.replace("选股", "").replace("筛选", "").strip()[:KEYWORD_MAX_LEN]
        if not keyword:
            return {"ok": True}
        result = await run_stock_screen(keyword)
    elif "行情" in text:
        code = text.replace("行情", "").strip()
        if not CODE_PATTERN.match(code):
            return {"ok": True}
        result = await run_quote(code)
    else:
        return {"ok": True}

    # 发送回复
    try:
        card_content = format_card(result)
        req = CreateMessageRequest.builder() \
            .receive_id_type("chat_id") \
            .request_body(
                CreateMessageRequestBody.builder()
                .receive_id(chat_id)
                .msg_type("interactive")
                .content(card_content)
                .build()
            ).build()

        _get_client().im.v1.message.create(req)
    except Exception as e:
        print(f"发送飞书消息失败: {e}", file=sys.stderr)

    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run(app, host="127.0.0.1", port=port)
