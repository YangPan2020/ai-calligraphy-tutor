# AI 书法导师字库入口

- 从项目根目录的 `AGENTS.md` 核对工作目录、虚拟环境和本地原图的保留要求。字帖通过 `calligraphy_tutor/profiles.json` 注册，登记原图和释文来源用 `knowledge/sources.json`。运行时通过 `calligraphy_tutor/numbered_reference.py` 按帖本读编号索引，`calligraphy_tutor/library.py` 按帖本和汉字检索。
- 新增馆藏单字库使用 `scripts/import_dpm_glyph_cells.py`。每套 `source-<edition>-<institution>` 下放 `pages.json`、`glyph-cells.json` 和已核对释文。页清单支持多个帖本通过 `image_directory` 引用同一份原图。字位按顺序记为 `[页, 列, 行, 字, [左, 上, 右, 下], 备注, 审核字段]`，边界以右、下像素排除计算。先用 `--check-only` 检查，再安装。保留字符已知但不适合单字评分的位置，按实际情况指定审核状态。
- 用户提供的下载目录只作取件来源。将原文件逐字节复制到 `data/references/source-<edition>-<institution>/`，核对源与副本的 SHA-256，保留原始文件名和相对文件名的映射。清单、导入和运行时只读取字库内副本，不依赖下载目录、绝对路径或指向外部的链接。
- 既有《颜勤礼碑》使用 `scripts/recrop_qinli.py` 和 `references/yan-qinli-recrop.json`。同一字位先核对原拓、当前编号、页、列、行和释字。用 `--check-only` 检查候选和页哈希，`--report` 导出处理记录。
- 编号索引在 `data/references` 下。《颜勤礼碑》用 `numbered-glyphs.json`，其他帖本用 `numbered/<profile_id>.json`。同字评分图和预览图可分别通过 SQLite 与编号索引追踪。验证新引用可打开、旧引用仍能读取，然后运行 `scripts/test.ps1`。
