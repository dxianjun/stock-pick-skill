#!/bin/bash
# 将 stock-pick skills 安装到 OpenClaw / Claude Code
# 用法: bash install.sh

set -e

# 基于脚本所在位置推导项目根目录
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SKILL_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
TARGET_DIR="$HOME/.claude/skills"
AGENT_DIR="$HOME/.agents/skills"

echo "项目目录: $SKILL_DIR"

# 创建目标目录
mkdir -p "$TARGET_DIR" "$AGENT_DIR"

# 安装 stock-pick (选股)
ln -sf "$SKILL_DIR/skills/select-stock" "$AGENT_DIR/stock-pick"
ln -sf "$SKILL_DIR/skills/select-stock" "$TARGET_DIR/stock-pick"
echo "已安装 stock-pick → $TARGET_DIR/stock-pick"

# 安装 stock-pick-data (金融数据查询)
ln -sf "$SKILL_DIR/skills/financial-data" "$AGENT_DIR/stock-pick-data"
ln -sf "$SKILL_DIR/skills/financial-data" "$TARGET_DIR/stock-pick-data"
echo "已安装 stock-pick-data → $TARGET_DIR/stock-pick-data"

# 安装 stock-realtime (实时行情)
ln -sf "$SKILL_DIR/skills/realtime-quote" "$AGENT_DIR/stock-realtime"
ln -sf "$SKILL_DIR/skills/realtime-quote" "$TARGET_DIR/stock-realtime"
echo "已安装 stock-realtime → $TARGET_DIR/stock-realtime"

# 安装 stock-tech-analysis (技术分析)
ln -sf "$SKILL_DIR/skills/tech-analysis" "$AGENT_DIR/stock-tech-analysis"
ln -sf "$SKILL_DIR/skills/tech-analysis" "$TARGET_DIR/stock-tech-analysis"
echo "已安装 stock-tech-analysis → $TARGET_DIR/stock-tech-analysis"

# 安装 Python 依赖
echo "检查 Python 依赖..."
pip3 install -q baostock pandas requests pyyaml 2>/dev/null || pip install -q baostock pandas requests pyyaml 2>/dev/null
echo "依赖安装完成。"

echo ""
echo "安装完成! 可用 skill:"
echo "  stock-pick           — A 股智能选股"
echo "  stock-pick-data      — A 股金融数据查询"
echo "  stock-realtime       — A 股实时行情"
echo "  stock-tech-analysis  — A 股技术分析"
