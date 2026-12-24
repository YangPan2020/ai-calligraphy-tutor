#!/usr/bin/env bash
# Local diagnostics only. Never capture pictures or request model inference.
set -euo pipefail
cd "$(dirname "$0")/.."
py=.venv-linux/bin/python
[[ -x $py ]] || { echo '请先运行 bash scripts/bootstrap.sh'; exit 1; }
"$py" - <<'PY'
from pathlib import Path
import platform
import socket
import sys
import tkinter as tk

import cv2
from calligraphy_tutor.platform_support import CAMERA_BACKENDS, video_indices
from calligraphy_tutor import app

print(platform.platform(), platform.python_version(), cv2.__version__)
print('采集后端', CAMERA_BACKENDS)
if not sys.platform.startswith('linux') or not cv2.videoio_registry.hasBackend(cv2.CAP_V4L2):
    raise SystemExit('当前 Python/OpenCV 无 Linux V4L2 支持')
print('视频设备节点', video_indices() or '未发现，仍可使用图片导入和历史复盘')
print('本地字库', '已找到索引' if Path('data/references/references.sqlite').exists() else '尚未导入')
try:
    with socket.create_connection(('127.0.0.1',11434), timeout=1):
        print('本机 Ollama 端口可连接，模型需单独验证')
except OSError:
    print('未连接到本机 Ollama，AI 识字/点评需启动本地服务')
try:
    root = tk.Tk()
    root.withdraw()
    print('Tk 图形显示可用', root.tk.call('info', 'patchlevel'))
    root.destroy()
except tk.TclError as error:
    print('无法访问桌面', error, '可通过 Xvfb 进行测试')
PY
espeak-ng -v cmn -b 1 -w /dev/null '书法练习' || echo '中文语音不可用，请检查 espeak-ng'
if [[ ${1:-} == --formats ]]; then
    [[ ${2:-0} =~ ^[0-9]+$ ]] || { echo '请输入数字设备号'; exit 2; }
    v4l2-ctl -d "/dev/video${2:-0}" --list-formats-ext --list-ctrls-menus
fi
