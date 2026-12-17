# 原帖字库清单与安装

## 故宫本《颜勤礼碑》

此目录提供馆藏原图 URL、SHA-256、字位坐标、编号及释文校读状态。册页按故宫博物院藏品新00045406登记。馆藏影像和模型权重由各自的来源方提供。

- [故宫博物院馆藏](https://www.dpm.org.cn/collection/impres/234175.html)
- [书格释文](https://old.shuge.org/ebook/yan-qinli-bei/)
- [维基文库释文固定版本](https://zh.wikisource.org/w/index.php?oldid=9685986)

`selectable` 标识有可用裁剪的字位。`passage_excluded` 标识单独校读的残拓片段。编号按册页和可见位置分配，保留留白、残损和未确认的字位，便于对照来源。`scripts/init_dpm_references.py` 可从清单复现本地参考库。


## 《智永真书千字文墨迹版》

采用[书法欣赏所载墨迹本](http://www.yac8.com/wap/news/17335.html)，与故宫宋拓关中本分开。仓库随附图源、哈希、释文和字位坐标清单 `references/source-zhiyong-ink-yac/`，不分发原图和裁图。将清单列出的原图按 `file` 名称保存到 `data/references/source-zhiyong-ink-yac/` 后安装：

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhiyong-ink --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhiyong-ink
```

正文只取图版 2–52 的楷书列，1,000 个字位完整保留；当前清单中 940 个可评分，60 个保留原图、可临写但不计分。选字列表默认从 #0001「天」开始，手动和自动换字不跳过残损位。卷首参阅[书法空间的同本影印](https://9610.com/zhy/02.jpg)及[书格校读资料](https://shuge.org/meet/topic/76882)。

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

加 `--check-only` 可先核对裁框和册页哈希。清单中的 `visual` 表示回到原页核对过的裁框，`screened` 表示通过墨迹边界和质量筛查的裁框。重裁样字保留原拓纹理，沿用同一预览尺寸。原拓残泐照实保留。


### 故宫博物院与台北故宫的单字字库

| 字帖 | 安装参数 | 本地原图目录 |
| --- | --- | --- |
| 智永真书千字文 | zhiyong-qianziwen | source-zhiyong-qianziwen-dpm |
| 赵孟頫行书洛神赋卷 | zhao-luoshen | source-zhao-luoshen-dpm |
| 赵孟頫行书临兰亭序卷 | zhao-lanting | source-zhao-lanting-dpm |
| 九成宫醴泉铭 | ouyang-jiucheng | source-ouyang-jiucheng-dpm |
| 赵孟頫行书闲居赋卷 | zhao-xianju | source-zhao-xianju-npm |
| 赵孟頫赤壁赋 | zhao-former-red-cliff | source-zhao-red-cliff-npm |
| 赵孟頫后赤壁赋 | zhao-latter-red-cliff | source-zhao-red-cliff-npm |

每套帖本的清单在本目录下，目录名包含对应的安装参数。馆藏图档放入表中所列的 data/references 子目录。图档版本、文件名和共享目录以 pages.json 为准。故宫博物院图档使用公开查看器的完整图版。台北故宫馆藏影像使用 PDF 副本中嵌入的 JPEG 原始数据。导入会校验原图 SHA-256 和字位坐标，并在更新数据库前备份。

从项目根目录运行以下命令，替换末尾参数可安装表中的其他帖本。加 --check-only 可只核对原图和样字。

```powershell
.\.venv\Scripts\python.exe scripts\import_dpm_glyph_cells.py zhao-xianju
```

已校对且有完整裁图的字位可用于临写。正文中的重文符号、原件残损或仍缺合格裁图的字位，可以按编号查看原图局部及审核说明。按上一字、下一字或定时换字时，程序跳过这些字位。

元趙孟頫書閒居賦　卷。國立故宮博物院，台北，CC BY 4.0 @ www.npm.gov.tw。字库样字经过裁切、纸底分离和居中。 [台北故宫藏品与开放授权](https://digitalarchive.npm.gov.tw/Collection/Detail/314?dep=P)

### 安装《赤壁赋》和《后赤壁赋》

两篇共用故書000081的 16 张原版图，分别从 #0001 起编号。前赋用图版 1–8，后赋从图版 8 左侧的题名起，到图版 13 的署款和纪年止。

从 [馆藏影像 PDF 副本](https://commons.wikimedia.org/wiki/File:NPM-%E6%95%85%E6%9B%B8000081_%E5%85%83%E8%B6%99%E5%AD%9F%E9%A0%AB%E6%9B%B8%E5%89%8D%E5%BE%8C%E8%B5%A4%E5%A3%81%E8%B3%A6_%E5%8D%B7.pdf) 下载原始 PDF，并将命令中的 `馆藏影像.pdf` 换成实际路径。提取脚本会校验并保留原始 JPEG，已有完整图档时可直接运行第二条命令。

```powershell
.\.venv\Scripts\python.exe scripts\extract_npm_pdf_pages.py references/source-zhao-red-cliff-npm/pages.json "馆藏影像.pdf" data/references/source-zhao-red-cliff-npm
.\.venv\Scripts\python.exe scripts\import_dpm_glyph_cells.py zhao-former-red-cliff zhao-latter-red-cliff
```

元趙孟頫書前後赤壁賦　卷。國立故宮博物院，台北，CC BY 4.0 @ www.npm.gov.tw。样字经裁切、纸底分离和居中。[台北故宫藏品、释文与开放授权](https://digitalarchive.npm.gov.tw/Collection/Detail/373?dep=P)

字帖录入与样字复核流程见 [字帖字库制作与复核 Skill](../knowledge/skills/calligraphy-copybook-library/SKILL.md)。

## 宋拓《集王圣教序》

按 [集古作 41 页宋拓册页](https://www.jiguzuo.com/shufa/song-ta-huai-ren-ji-wang-shu-sheng-jiao-xu-41-ye.html) 的高清图档建立。把 `references/source-shengjiao-jiguzuo/pages.json` 所列 JPEG 原图复制到 `data/references/source-shengjiao-jiguzuo/`，按 `file` 字段命名为 `01.jpg` 至 `41.jpg`。SHA-256 用来匹配册页版本。图版 05–40 建立 1,902 个字位，其中 20 个错裁字位已回到原页重定位。编号选字和同字检索显示原拓裁片，空间不足时等比缩小。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py shengjiao --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py shengjiao
```

## 颜真卿《东方朔画赞碑》

本地安装需要与清单 SHA-256 一致的碑阳、碑阴 PDF。将下列 PDF 参数替换为本机文件名或绝对路径。提取程序直接保存 PDF 内嵌 JPEG，保留扫描分辨率。

```powershell
.\.venv\Scripts\python.exe scripts/extract_npm_pdf_pages.py references/source-yan-dongfang-local/extract-yang.json "<碑阳 PDF 路径>" data/references/source-yan-dongfang-local
.\.venv\Scripts\python.exe scripts/extract_npm_pdf_pages.py references/source-yan-dongfang-local/extract-yin.json "<碑阴 PDF 路径>" data/references/source-yan-dongfang-local
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py yan-dongfang --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py yan-dongfang
```

碑阳 PDF 第 9–112 页收录 615 字，碑阴 PDF 第 9–78 页收录 414 字。两面连续编号，界面注明碑面和 PDF 页码。47 字已通过评分门槛，其他字位保留原拓供临写。[台北故宫释文](https://digitalarchive.npm.gov.tw/Collection/Detail/30801?dep=P)用于对读。两帖的原始 PDF、JPEG、裁片和运行数据库均由使用者在本机保存。
