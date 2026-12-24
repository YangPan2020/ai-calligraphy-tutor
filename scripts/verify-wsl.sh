#!/usr/bin/env bash
# Use temporary practice folders and never open a camera.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ $(uname -s) != Linux ]]; then echo '请在 WSL 中运行'; exit 1; fi
source /etc/os-release
echo "$PRETTY_NAME $(uname -r)"
for f in start.sh scripts/*.sh; do bash -n "$f"; done
echo 'Bash 语法检查通过'
bash scripts/bootstrap.sh "$@"
bash scripts/doctor.sh
bash start.sh --help
.venv-linux/bin/python test/camera_probe.py --help
# Tests that instantiate the real Tk application use a temporary data root.
timeout 90s xvfb-run -a -s "-screen 0 1920x1080x24" .venv-linux/bin/python -B test/ubuntu_smoke.py
timeout 300s bash scripts/test.sh --headless
echo "Ubuntu 验证通过 $PRETTY_NAME"
