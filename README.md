# AI书法导师

在 Windows 上运行的本地书法临习工具。用 USB 摄像头观察落笔和收笔，将习作与同一位置的原拓对齐，展示字形叠图、临帖匹配分、改进建议和本地练习记录。默认使用系统 Ollama 上的 **Qwen3-VL 4B Instruct**。

![AI 书法导师界面，展示《颜勤礼碑》原帖、习作、同字叠图和点评](docs/images/desktop-preview.png)

## 本次更新

- 实时临写结合笔尖活动、纸面露出和新墨迹截取单字。选定原帖时，以原字比例辅助过滤残片。
- 系统 Ollama 统一用 Qwen3-VL 4B 定位和识字复核，模型选单控制 AI 点评。温、溫可进入同字对照。
- 叠图从显示时起保留至少 15 秒。取景继续采集，写完的新字按顺序处理。
- 《颜勤礼碑》实时点评先显示字形测量，再用习作和原拓生成短评。颜楷评价依据与复练规则见[颜体楷书技能](knowledge/skills/yan-kaishu/SKILL.md)。

## 快速上手

准备 Windows 11、带 Tk 的 Python 3.12、Git 和 Ollama。USB 摄像头用于实时临写，也可以直接导入习作照片。

```powershell
git clone https://github.com/YangPan2020/ai-calligraphy-tutor.git
cd ai-calligraphy-tutor
.\scripts\bootstrap.ps1
```

从 Windows 开始菜单打开 Ollama，下载默认模型。已有该模型时可跳过下载。模型由系统 Ollama 管理，模型大小约 3.3 GB。 [Ollama 模型页](https://ollama.com/library/qwen3-vl:4b-instruct)

```powershell
ollama pull qwen3-vl:4b-instruct
```

第一次启动前，可初始化 **故宫本《颜勤礼碑》编号参考库**。脚本按来源清单下载馆方原图至本机，校验哈希后裁图并写入本地字库。也可用 `--local-pages <目录>` 复用同批原图，或用 `--output <新目录>` 单独生成一份字库。已有本地字库时初始化会停止，以保护现有内容。

```powershell
.\.venv\Scripts\python.exe scripts\init_dpm_references.py
.\start.ps1 -CameraPreview
```

只想导入习作和本地参考图时，可跳过字库初始化，直接运行启动命令。双击 `local-tutor.cmd` 也能打开应用并预览摄像头。

## 练习方式

| 场景 | 在应用中操作 |
| --- | --- |
| 跟着原帖写 | 点击「选拓本字」，按编号或汉字选择原拓。可以用「上一字」「下一字」切换，也可设置定时换字。 |
| 实时单字 | 开启实时临写，等取景区提示开始书写。摄像头持续观察纸面，收笔后提交最近的字。需要时可手动缩小书写区。 |
| 一页写完再点评 | 点击一次「识字并对照」。竖排列内从上到下、列间从右到左识别和复核。同字写多遍时只保留最早确认的一遍，然后按去重后的顺序定位原帖，再逐字取对应编号。 |
| 回听与复盘 | 点击「朗读点评」使用 Windows 默认音频设备，或用「同字历史」回看往次记录。 |

叠图中原帖为灰黑色、习作为蓝色。匹配分来自墨迹、宽高和布白等图像测量。毛笔被手挡住时，摄像头无法恢复不可见的动作。识字存疑、段落有歧义或对应裁图残损时会跳过同字评分。AI 点评可用于复练参考。

## 本次更新

- 整页识字按首次出现的顺序去重。同一个字练了多遍时，只取最早通过复核的一遍，再按去重后的字序定位同段原帖。
- 主界面换成淡水墨页眉和宣纸色工作区。习作与叠图等宽展示，评分和复练建议更清晰。
- 摄像头取景区去掉两行常驻状态，腾出更多空间显示画面。连接失败时在取景区提示。
- 页眉和 Windows 任务栏统一使用竖笔落墨图标。任务栏图标针对 24、30、36 像素等尺寸分别绘制。

## 字帖及模型支持

- **颜真卿《颜勤礼碑》**是当前重点。默认字库清单有 1,668 个编号，其中 1,559 个提供对应裁图。留白、残损和待核字位保留编号。 [故宫博物院藏品页](https://www.dpm.org.cn/collection/impres/234175.html) · [书格释文](https://old.shuge.org/ebook/yan-qinli-bei/)
- 《自书告身帖》和《竹山堂连句》提供基础观察配置，参考图可在本机导入。其他书家、帖本和书体可沿配置与点评规则接口扩展。
- 默认后端为本机 Ollama `127.0.0.1:11434`。项目另有本机 llama.cpp 适配入口和实验性 Qwen4 配置，具体用法见[部署文档](docs/DEPLOYMENT.md)。

## 目录与开发

| 位置 | 内容 |
| --- | --- |
| `app.py`、`capture.py`、`writing_tracker.py` | 桌面界面、摄像头采集、纸面与笔迹跟踪 |
| `automatic_tutor.py`、`passage_match.py` | 整页识别、复核和编号对齐 |
| `engine.py`、`vision_adapter.py`、`report_contract.py` | 本地模型适配、点评证据与输出校验 |
| `profiles.json`、`knowledge/`、`references/` | 帖本配置、来源说明及公开字库定位元数据 |
| `scripts/`、`test_*.py`、`docs/` | 安装、测试、架构和学习笔记 |
| `ui_theme.py`、`assets/` | 桌面主题、水墨页眉和 Windows 图标 |

运行 `.\scripts\test.ps1` 执行自动回归。模型服务运行后，可用 `.\.venv\Scripts\python.exe scripts\vision_smoke.py --native` 验证多模态推理。更多资料见 [Harness 架构](docs/HARNESS_DESIGN.md)、[学习笔记](docs/LEARNING_NOTES.md)和[贡献指南](CONTRIBUTING.md)。

习作照片、录像和点评保存在本机 `data/`，模型请求发往本机环回地址。公开仓库包含项目源码、文档、测试、界面素材、来源定位元数据和上方演示截图。源码采用 [Apache-2.0](LICENSE)。馆藏图像和模型权重分别以来源方的使用条款为准。
