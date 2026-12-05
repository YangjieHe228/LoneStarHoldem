#!/bin/bash
# 单人德州（短牌德州单人陪练）一键启动脚本
# 桌面快捷方式「单人德州.command」会调用本文件；也可在本目录直接双击运行。

set -euo pipefail

# 解析脚本真实所在目录，兼容从符号链接调用的情况
SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  LINK="$(readlink "$SOURCE")"
  if [[ "$LINK" = /* ]]; then
    SOURCE="$LINK"
  else
    SOURCE="$DIR/$LINK"
  fi
done
PROJECT_DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"

cd "$PROJECT_DIR"

POKER="$PROJECT_DIR/.venv/bin/poker"
if [ ! -x "$POKER" ]; then
  echo "未找到游戏启动器：$POKER" >&2
  echo "请在项目目录执行：python -m venv .venv && .venv/bin/pip install -e '.[dev]'" >&2
  read -r -p "按回车键关闭窗口..." || true
  exit 1
fi

printf '========================================\n'
printf ' 单人德州 · 短牌德州扑克单人陪练\n'
printf '========================================\n'
printf ' 输入 h 查看命令表，输入 q 退出。\n\n'

exec "$POKER" "$@"
