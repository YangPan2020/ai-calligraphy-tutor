# 原帖字库清单与安装

## 故宫本《颜勤礼碑》

此目录提供馆藏原图 URL、SHA-256、字位坐标、编号及释文校读状态。册页按故宫博物院藏品新00045406登记。馆藏影像和模型权重由各自的来源方提供。

- [故宫博物院馆藏](https://www.dpm.org.cn/collection/impres/234175.html)
- [书格释文](https://old.shuge.org/ebook/yan-qinli-bei/)
- [维基文库释文固定版本](https://zh.wikisource.org/w/index.php?oldid=9685986)

`selectable` 标识有可用裁剪的字位。`passage_excluded` 标识单独校读的残拓片段。编号按册页和可见位置分配，保留留白、残损和未确认的字位，便于对照来源。`scripts/init_dpm_references.py` 可从清单复现本地参考库。


## 按帖本安装原字

每套字库使用相同的字位结构。编号在当前帖本内有效，字位保留图号、列与字的位置、原图哈希和原图裁剪坐标。选字、相邻字位和整页对齐先按帖本查索引。可用单字进入本地 SQLite 参考库。

- 《颜勤礼碑》读取既有编号索引。
- 《竹山堂连句》采用故宫藏册的 15 开大字部分。馆藏图册中的题签、题跋图保留在本机来源目录。
- 《自书告身帖》采用三张指定截图中的大字正文与日期。卷面重叠、印章和小字另作原图背景。

```powershell
.\.venv\Scripts\python.exe scripts/import_ink_references.py references/yan-zhushantang-columns.json
.\.venv\Scripts\python.exe scripts/import_ink_references.py references/yan-gaoshen-columns.json --images "第一张.png" "第二张.png" "第三张.png"
```

运行《自书告身帖》的命令时，请将三个文件名替换为本机截图的路径，并按卷面顺序传入。

新增墨迹帖本时，在评价配置中注册稳定的帖本 ID，并准备对应的列坐标清单。清单按阅读顺序列出图片、每列左右边界、正文释字及逐字纵向区间。可用本地图片，也可在清单中配置下载地址与坐标网格。导入脚本按帖本 ID 写入独立索引，校验坐标并保存原裁图和比较用图。疑难字标记为 `?`，选字界面支持按编号查看。更新后旧裁图仍供历史记录读取，已替换的裁图退出默认检索。

- [故宫博物院《竹山堂连句》](https://www.dpm.org.cn/collection/handwriting/231115.html)
- [《竹山连句题潘氏书堂》校读参考](https://f5f8.com/tangsi.php?id=8PU43X7&type=view)
- [《自书告身帖》释文校读参考](https://zh.wikisource.org/w/index.php?oldid=2709757)

### 更新已安装的故宫本裁框

首次建好故宫本《颜勤礼碑》后，可在项目根目录应用当前裁框。脚本在入库前核对册页哈希、原帖编号和释字，并保留既有练习所引用的旧图。

```powershell
.\.venv\Scripts\python.exe scripts/recrop_qinli.py
```

清单中的 `visual` 表示回到原页核对过的裁框，`screened` 表示通过墨迹边界和质量筛查的裁框。原拓残泐照实保留。


### 故宫博物院与台北故宫的单字字库

| 字帖 | 安装参数 | 本地原图目录 |
| --- | --- | --- |
| 智永真书千字文 | zhiyong-qianziwen | source-zhiyong-qianziwen-dpm |
| 赵孟頫行书洛神赋卷 | zhao-luoshen | source-zhao-luoshen-dpm |
| 赵孟頫行书临兰亭序卷 | zhao-lanting | source-zhao-lanting-dpm |
| 九成宫醴泉铭 | ouyang-jiucheng | source-ouyang-jiucheng-dpm |
| 赵孟頫行书闲居赋卷 | zhao-xianju | source-zhao-xianju-npm |

每套帖本的清单在本目录同名子目录内。把对应馆藏图档放入 data/references 下的子目录，文件名和图档版本以 pages.json 为准。故宫博物院图档以清单列出的公开查看器完整图版为依据，缩略图坐标与清单不兼容。台北故宫《闲居赋》的 pages.json 列出馆藏页与开放 PDF 副本，图档使用其中嵌入的 JPEG 原始数据。导入会校验原图 SHA-256 和字位坐标，并在更新数据库前备份。

从项目根目录运行以下命令，替换末尾参数可安装表中的其他帖本。加 --check-only 可只核对原图和样字。

```powershell
.\.venv\Scripts\python.exe scripts\import_dpm_glyph_cells.py zhao-xianju
```

已校对且有完整裁图的字位可用于临写。正文中的重文符号、原件残损或仍缺合格裁图的字位，可以按编号查看原图局部及审核说明。按上一字、下一字或定时换字时，程序跳过这些字位。

元趙孟頫書閒居賦　卷。國立故宮博物院，台北，CC BY 4.0 @ www.npm.gov.tw。字库样字经过裁切、纸底分离和居中。 [台北故宫藏品与开放授权](https://digitalarchive.npm.gov.tw/Collection/Detail/314?dep=P)
