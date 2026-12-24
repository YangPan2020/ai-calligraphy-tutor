#!/usr/bin/env bash
# Install only inside the Linux project venv unless explicitly asked for OS packages.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-}" in
    --help|-h) echo 'bash scripts/bootstrap.sh [--install-system]'; exit 0 ;;
    ""|--install-system) ;;
    *) echo '未知参数，请使用 --help' >&2; exit 2 ;;
esac
if [[ $(uname -s) != Linux ]]; then
    echo '请在 Ubuntu 终端内运行此脚本。' >&2
    exit 1
fi
packages=(python3 python3-venv python3-tk fonts-noto-cjk libgl1 libglib2.0-0
          libxkbcommon-x11-0 xdg-utils espeak-ng v4l-utils xvfb xauth)
missing=()
for pkg in "${packages[@]}"; do
    if [[ $(dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null || true) != "install ok installed" ]]; then
        missing+=("$pkg")
    fi
done
if (( ${#missing[@]} )); then
    printf '缺少系统软件包 %s\n' "${missing[*]}"
    if [[ ${1:-} != --install-system ]]; then
        echo '可运行 bash scripts/bootstrap.sh --install-system 安装上述软件包。'
        exit 1
    fi
    admin=()
    if (( EUID != 0 )); then admin=(sudo); fi
    "${admin[@]}" apt-get update
    "${admin[@]}" apt-get install "${missing[@]}"
fi
python3 -c 'import sys; assert sys.version_info >= (3,10), "需要 Python 3.10 或更高版本"'
if [[ ! -x .venv-linux/bin/python ]]; then
    python3 -m venv --copies .venv-linux
fi
py=.venv-linux/bin/python
"$py" -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
"$py" -m pip check
"$py" -c 'import tkinter, cv2, numpy, requests, PIL.ImageTk, calligraphy_tutor.app; print("Ubuntu 依赖检查通过，OpenCV", cv2.__version__)'
echo '运行 bash start.sh 打开桌面，bash scripts/test.sh 执行测试。'
