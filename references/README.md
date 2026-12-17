# 原帖字库清单与安装

## 故宫本《颜勤礼碑》

此目录提供馆藏原图 URL、SHA-256、字位坐标、编号及释文校读状态。册页按故宫博物院藏品新00045406登记。馆藏影像和模型权重由各自的来源方提供。

- [故宫博物院馆藏](https://www.dpm.org.cn/collection/impres/234175.html)
- [书格释文](https://old.shuge.org/ebook/yan-qinli-bei/)
- [维基文库释文固定版本](https://zh.wikisource.org/w/index.php?oldid=9685986)

`selectable` 标识有可用裁剪的字位。`passage_excluded` 标识单独校读的残拓片段。编号按册页和可见位置分配，保留留白、残损和未确认的字位，便于对照来源。`scripts/init_dpm_references.py` 可从清单复现本地参考库。


## 《智永真书千字文墨迹版》

采用[书法欣赏所载《真草千字文》墨迹本](http://www.yac8.com/wap/news/17335.html)，与既有故宫宋拓关中本分开。图档及清单位于本机 `data/references/source-zhiyong-ink-yac`。正文用图版 2–52，仅取楷书列；保留 1,000 个释文字位，不收草书列或题跋。原图哈希、坐标和复核状态随字位记录；未通过裁图复核或源图残损的字位仅供查阅，不进入评分。图版仅作本机临写参考，不随仓库发布。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhiyong-ink --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhiyong-ink
```

安装后在「帖本」选择「智永真书千字文墨迹版」，再按编号或汉字选原帖字。默认显示全部编号；「只看可评分」是可选筛选。手动或定时换字都不会跳过残损位；这类字可选原图临写，但不会以残缺轮廓打分。卷首原图另对照[书法空间的同本影印](https://9610.com/zhy/02.jpg)，释文与版本沿革参阅[书格校读资料](https://shuge.org/meet/topic/76882)。

## 宋拓《集王圣教序》

采用[集古作 41 页宋拓册页](https://www.jiguzuo.com/shufa/song-ta-huai-ren-ji-wang-shu-sheng-jiao-xu-41-ye.html)，以用户购得的 JPEG 原图为准。原图副本、文件名映射、SHA-256、释文、裁框与审核记录在本机 `data/references/source-shengjiao-jiguzuo/`，不依赖下载目录。碑文为图版 05–40，含碑末刻石署款；图版 01–04 和 41 的题签、题跋等不收入碑文字序。台北故宫释文只作对读，不替换此本字形。

项目使用的高清整页是 `source-shengjiao-jiguzuo/01.jpg` 至 `41.jpg`。同级 `source-shengjiao-jiguzuo-previews/` 仅存早期网页缩略图。编号选字及在字库中选用同一参考时，界面显示 `source-crops/` 中对应的原像素裁片，按可用空间等比缩小。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py shengjiao --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py shengjiao
```

选「集王圣教序」可按编号浏览和临写；默认保留所有已定位字位。单字裁框分批复核，未达评分要求的原图局部不计分。核对残损、重文符号和原帖异体时请查 `review-notes.json`；不要仅据编号数量认定图像审核完成。

## 赵孟頫《梅花诗》拓本

采用[书法欣赏所载《渤海藏真帖》第八册](http://m.yac8.com/news/16657.html)，下载正文三个网页的 12 张原始 JPEG，保存在 `data/references/source-zhao-meihua-yac/`。清单记录原图 URL、文件名、尺寸、SHA-256、逐字裁框和审核状态。按原图纳入题名、实际所录三组苏诗和赵孟頫书款，不以通行校本补造未见原字；重文符号保留编号但不计分。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhao-meihua --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhao-meihua
```

安装后在「帖本」选择「赵孟頫梅花诗」。待复核字位仍可从原图临写。

## 按帖本安装原字

每套字库使用相同的字位结构。编号在当前帖本内有效，字位保留图号、列与字的位置、原图哈希和原图裁剪坐标。选字、相邻字位和整页对齐先按帖本查索引。三帖的可用单字都进入现有 SQLite 参考库。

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

### 台北故宫藏《赵孟頫行书闲居赋卷》

图档和字位清单位于本地的 data/references/source-zhao-xianju-npm 目录。样字按馆方本幅释文依次编号，正文与署款用图版 1–6，重叠段只取一次。连写、重文符号、印章相叠和细笔不足等字位可按编号查看原图局部。逐字临写使用通过裁图检查的已校对样字。

如已备齐该目录的原图与清单，运行以下命令安装。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhao-xianju
```

元趙孟頫書閒居賦　卷。國立故宮博物院，台北，CC BY 4.0 @ www.npm.gov.tw。样字经裁切、纸底分离和居中。 [馆藏、释文与开放授权](https://digitalarchive.npm.gov.tw/Collection/Detail/314?dep=P)

### 台北故宫藏《赵孟頫书前后赤壁赋卷》

「赵孟頫赤壁赋」和「赵孟頫后赤壁赋」各自从 #0001 编号，共用故書000081的 16 张原图。原图和馆藏影像 PDF 位于本地的 `data/references/source-zhao-red-cliff-npm`。前赋使用图版 1–8，后赋从图版 8 左侧题名起，到图版 13 署款和纪年止。各自的释文和裁框保留原卷字形与字位。重文符号及仍无法完整分离的字位可按编号查看。

图档和两套字位清单齐备后，可在项目根目录运行以下命令安装。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py zhao-former-red-cliff zhao-latter-red-cliff
```

元趙孟頫書前後赤壁賦　卷。國立故宮博物院，台北，CC BY 4.0 @ www.npm.gov.tw。样字经裁切、纸底分离和居中。[馆藏、释文与开放授权](https://digitalarchive.npm.gov.tw/Collection/Detail/373?dep=P)

## 颜真卿《东方朔画赞碑》

字库使用用户提供的碑阳、碑阴 PDF。原文件、逐页原始 JPEG 和裁框清单保存在本机 `data/references/source-yan-dongfang-local/`。两份 PDF 均为逐页嵌图的出版图版。JPEG 直接从 PDF 提取，预览为原生像素裁片。碑阳 PDF 第 9–112 页接碑阴 PDF 第 9–78 页，每页先右列后左列。两册第 1–8 页的出版资料、排印释文和题签图予以保存。楷书字库的编号从碑阳题名连续排到碑阴纪年末字。

[台北故宫合册释文](https://digitalarchive.npm.gov.tw/Collection/Detail/30801?dep=P)和[碑阴释文](https://digitalarchive.npm.gov.tw/Collection/Detail/19446?dep=P)供对读，异体及残泐按用户版拓片记录。原图哈希、PDF 页码和来源见 `pages.json`，审核说明见 `review-notes.json`。

```powershell
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py yan-dongfang --check-only
.\.venv\Scripts\python.exe scripts/import_dpm_glyph_cells.py yan-dongfang
```
