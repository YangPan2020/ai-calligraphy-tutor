#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export CALLIGRAPHY_ENGINE="${CALLIGRAPHY_ENGINE:-ollama}"
export CALLIGRAPHY_CAMERA_PREVIEW=0 CALLIGRAPHY_AUTO_TUTOR=0 CALLIGRAPHY_ROTATE_CAMERA=0
export CALLIGRAPHY_REVIEW_SAMPLE=""
while (( $# )); do
    case "$1" in
        --camera-preview) export CALLIGRAPHY_CAMERA_PREVIEW=1 ;;
        --rotate-camera) export CALLIGRAPHY_ROTATE_CAMERA=1 ;;
        --auto-tutor) export CALLIGRAPHY_AUTO_TUTOR=1 ;;
        --camera-index|--model|--engine|--review-report)
            if [[ -z ${2:-} ]]; then echo "$1 需要参数" >&2; exit 2; fi
            case "$1" in
                --camera-index)
                    [[ $2 =~ ^[0-9]+$ ]] || { echo '设备编号应为非负整数' >&2; exit 2; }
                    export CALLIGRAPHY_CAMERA_INDEX="$2" ;;
                --model) export CALLIGRAPHY_MODEL="$2" ;;
                --engine) export CALLIGRAPHY_ENGINE="$2" ;;
                --review-report) export CALLIGRAPHY_REVIEW_SAMPLE="$2" ;;
            esac
            shift ;;
        --help|-h)
            echo 'bash start.sh [--camera-preview] [--camera-index N] [--rotate-camera] [--auto-tutor]'
            echo '              [--engine ollama|llama.cpp] [--model NAME] [--review-report DIRECTORY]'
            exit 0 ;;
        *) echo "未知选项 $1，请使用 --help" >&2; exit 2 ;;
    esac
    shift
done
case "$CALLIGRAPHY_ENGINE" in
    ollama|llama.cpp) ;;
    *) echo '请指定 ollama 或 llama.cpp' >&2; exit 2 ;;
esac
if [[ ! -x .venv-linux/bin/python ]]; then
    echo '请先运行 bash scripts/bootstrap.sh' >&2; exit 1
fi
if [[ -z ${DISPLAY:-} ]]; then
    echo '当前没有图形显示，请在 Ubuntu 桌面或 WSLg 中启动。无界面验证可运行 bash scripts/test.sh。' >&2
    exit 1
fi
exec .venv-linux/bin/python app.py
