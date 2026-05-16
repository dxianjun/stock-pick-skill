#!/bin/bash
# ============================================================
#  A 股智能选股 — 一键安装脚本
#  支持: OpenClaw / Claude Code / 独立 CLI 三种模式
#  用法: bash setup.sh
# ============================================================
set -e

# 颜色
GREEN='\033[0;32m'
BLUE='\033[0;34m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

echo ""
echo -e "${BLUE}══════════════════════════════════════════════════${NC}"
echo -e "${BLUE}   A 股智能选股 — 安装向导${NC}"
echo -e "${BLUE}══════════════════════════════════════════════════${NC}"
echo ""

# ── 0. 检查 Python ──
echo -e "${YELLOW}[1/4] 检查环境...${NC}"
if command -v python3 &>/dev/null; then
    PY=python3
    PIP=pip3
elif command -v python &>/dev/null; then
    PY=python
    PIP=pip
else
    echo -e "${RED}错误: 未找到 Python 3.10+，请先安装 Python。${NC}"
    exit 1
fi

PY_VER=$($PY -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')")
echo "  Python: $($PY --version 2>&1)"

if $PY -c "import sys; exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
    echo -e "  版本: ${GREEN}${PY_VER} ✓${NC}"
else
    echo -e "${RED}错误: Python 版本 ${PY_VER} 过低，需要 3.10+${NC}"
    exit 1
fi

# ── 1. 推导项目路径 ──
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
echo ""
echo -e "${YELLOW}[2/4] 安装 Python 依赖...${NC}"
echo "  项目目录: ${SCRIPT_DIR}"

$PIP install --quiet -r "${SCRIPT_DIR}/requirements.txt" 2>/dev/null || \
    $PIP install --break-system-packages --quiet -r "${SCRIPT_DIR}/requirements.txt" 2>/dev/null || {
    echo -e "${RED}  依赖安装失败，请手动执行: pip3 install -r requirements.txt${NC}"
    exit 1
}
echo -e "  ${GREEN}依赖安装完成 ✓${NC}"

# ── 2. 创建必要目录 ──
echo ""
echo -e "${YELLOW}[3/4] 初始化目录...${NC}"
mkdir -p "${SCRIPT_DIR}/skills/select-stock/scripts/output"
mkdir -p "${SCRIPT_DIR}/adapters/reports"
echo -e "  ${GREEN}目录就绪 ✓${NC}"

# ── 3. 安装 skill 到 OpenClaw / Claude Code ──
echo ""
echo -e "${YELLOW}[4/4] 注册技能...${NC}"

SKILLS=(
    "select-stock:stock-pick:📈"
    "financial-data:stock-pick-data:📊"
    "realtime-quote:stock-realtime:💹"
    "tech-analysis:stock-tech-analysis:📉"
)

REGISTRY_DIRS=(
    "$HOME/.claude/skills"
    "$HOME/.agents/skills"
)

for dir in "${REGISTRY_DIRS[@]}"; do
    mkdir -p "$dir"
    for entry in "${SKILLS[@]}"; do
        IFS=':' read -r folder name emoji <<< "$entry"
        ln -sf "${SCRIPT_DIR}/skills/${folder}" "${dir}/${name}" 2>/dev/null && \
            echo "  ${emoji} ${name} → ${dir}/${name}" || true
    done
done

echo -e "  ${GREEN}技能注册完成 ✓${NC}"

# ── 完成 ──
echo ""
echo -e "${GREEN}══════════════════════════════════════════════════${NC}"
echo -e "${GREEN}   安装成功！${NC}"
echo -e "${GREEN}══════════════════════════════════════════════════${NC}"
echo ""
echo "  可用技能:"
echo "    📈 stock-pick           智能选股（条件/策略/板块）"
echo "    📊 stock-pick-data      金融数据查询（行情/财务/估值）"
echo "    💹 stock-realtime       实时行情（新浪财经）"
echo "    📉 stock-tech-analysis  技术分析（MACD/周线趋势/大盘推演）"
echo ""
echo "  快速体验:"
echo "    cd ${SCRIPT_DIR}"
echo "    python3 skills/select-stock/scripts/stock_screen.py screen --keyword \"ROE大于15\""
echo "    python3 skills/financial-data/scripts/query.py quote --code 600519"
echo "    python3 skills/realtime-quote/scripts/sina_quote.py quote --codes sh600519"
echo "    python3 skills/financial-data/scripts/tech_analysis.py market-index"
echo ""
echo "  启动 Web API 服务:"
echo "    uvicorn adapters.web.app:app --host 0.0.0.0 --port 8000"
echo ""
echo "  启动飞书机器人:"
echo "    FEISHU_APP_ID=x FEISHU_APP_SECRET=y python3 adapters/feishu/handler.py"
echo ""
