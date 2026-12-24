# Ubuntu 22.04 桌面与 WSL2

Windows 和 Ubuntu 共用应用源码。Linux 使用 .venv-linux，不会调用 Windows 的 .venv。脚本均从项目根目录用 Bash 启动。推荐将独立安装的项目放在 Ubuntu 主目录内。

## 初次安装

~~~bash
bash scripts/bootstrap.sh --install-system
bash scripts/doctor.sh
bash start.sh
~~~

安装脚本检查系统软件包。指定 --install-system 时，会在缺包时调用 apt-get，按终端提示确认。已有系统依赖可省略该参数。使用项目虚拟环境和 requirements.txt 安装适合当前 Python 的二进制包，避免使用 Windows 锁定文件。安装需要访问 Ubuntu 软件源和 Python 软件源，不会下载大模型或字帖。

应用菜单和桌面快捷方式可用以下命令安装。若桌面提示不信任启动器，检查内容后选择「允许启动」。项目移动后重新运行。

~~~bash
.venv-linux/bin/python scripts/install_desktop.py
~~~

## 练习和摄像头

- 启动不自动开摄像头。点击「连接／重试」或使用下列预览命令。Linux 下拉框只列出设备节点，部分节点只能输出元数据。编号 2 表示 /dev/video2。
- 设备默认使用 V4L2。打开设置，选择「自动（最高可用）」。根据实际帧率切换到 MJPG 高清档位，曝光、白平衡和对焦的支持范围由驱动决定。更换系统后请重新调节参数和框选书写区。
- 下列命令按需运行。--formats 只查询设备能力，camera_probe 会实际打开镜头并报告分辨率及帧率，不保存照片。检查视频设备的读写权限和是否被其他应用占用，不要以 root 启动应用。

~~~bash
bash scripts/doctor.sh --formats 0
.venv-linux/bin/python test/camera_probe.py --index 0
bash start.sh --camera-index 0 --camera-preview --rotate-camera
~~~

- 朗读使用本地 espeak-ng 中文语音。复盘报告、视频、练习目录由 xdg-open 交给桌面默认程序打开。没有桌面环境时无法验证这些功能。
- 安装 Linux 版 Ollama 后，若服务未运行，单独在终端执行 ollama serve。首次使用模型需自行执行 ollama pull qwen3-vl:4b-instruct，再用 ollama list 核实。本地服务默认连接 127.0.0.1:11434。WSL 中的此地址未必能访问 Windows 服务。请不要为连接模型将服务暴露到公网。
- 支持 bash start.sh --engine ollama --model qwen3-vl:4b-instruct，也支持 --engine llama.cpp --model local，需另行启动本机 8080 端口的兼容服务。
- 未安装模型仍可打开应用、使用本地字库、导入图片和浏览历史。自动识字与 AI 点评需要本地视觉模型。

## 字库和练习记录

同一份项目在 WSL 内可直接访问 /mnt/c/mywork/calligraphy-agent。请先退出 Windows 应用，不要两个系统同时写同一数据目录。若迁移至独立的 Ubuntu 主机，先关闭应用、备份 data，再复制 data/references、data/sessions 和 data/practice-position.json 到新项目对应位置，保留目录层级。不覆盖已有练习数据，不复制 .venv、.venv-linux 或相机设置。SQLite 字库与图片必须一起复制。只有源码时需另行准备本地字库。

## WSL 验证

在 Windows PowerShell 中执行以下命令。需要 WSL 已安装 Ubuntu-22.04。

~~~powershell
wsl.exe -d Ubuntu-22.04 --cd C:\mywork\calligraphy-agent --exec bash scripts/verify-wsl.sh --install-system
~~~

脚本会检查 Bash 语法、创建 Linux 虚拟环境、诊断依赖和模型端口、使用 Xvfb 验证 Tk 窗口、合成图片导入和 MJPG 录像回放，再执行完整回归。测试不打开 USB 摄像头、不调用模型推理。日常回归运行 bash scripts/test.sh。无图形显示时自动使用 Xvfb。实际交互需 WSLg 或 Ubuntu 桌面。没有 /dev/video* 时，Windows 能使用的 USB 镜头不会自动出现在 WSL 内，需要先解决 USB 转发和内核驱动支持，也可以直接在原生 Ubuntu 验收。

## 回退

Windows 原入口 start.ps1 和 local-tutor.cmd 保留。如需停用 Ubuntu 版，关闭应用后移除专用 .venv-linux 和安装脚本报告的快捷方式，保留 data。系统软件包可能由其他程序共用。
