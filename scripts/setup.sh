#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -c 'import sys; assert sys.version_info >= (3, 10), "需要 Python 3.10 或更高版本"'
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
echo "安装完成。运行 ./start.command，或在 Finder 中双击 start.command。"
