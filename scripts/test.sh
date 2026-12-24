#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
py=.venv-linux/bin/python
if [[ ! -x $py ]]; then echo '请先运行 bash scripts/bootstrap.sh' >&2; exit 1; fi
export PYTHONDONTWRITEBYTECODE=1
unset CALLIGRAPHY_AUTO_TUTOR CALLIGRAPHY_CAMERA_PREVIEW CALLIGRAPHY_WINDOWS_CAMERA CALLIGRAPHY_REVIEW_SAMPLE
runner=()
if [[ -z ${DISPLAY:-} || ${1:-} == --headless ]]; then
    runner=(xvfb-run -a -s "-screen 0 1920x1080x24")
    echo '使用 Xvfb 虚拟显示测试 Tk 桌面'
fi
exec "${runner[@]}" "$py" - <<'PY'
import tempfile
import unittest
from pathlib import Path
from calligraphy_tutor import app

with tempfile.TemporaryDirectory() as temp:
    app.DATA = Path(temp)/'sessions'
    tests = unittest.defaultTestLoader.discover('test', top_level_dir='.')
    result = unittest.TextTestRunner(verbosity=2).run(tests)
    raise SystemExit(0 if result.testsRun and result.wasSuccessful() else 1)
PY
