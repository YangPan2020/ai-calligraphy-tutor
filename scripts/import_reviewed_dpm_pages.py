"""Import glyphs checked against DPM images and the Shuge transcript."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
from datetime import datetime

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from calligraphy_tutor.engine import geometry, read_image, save_image
from calligraphy_tutor.library import Library

EDITION = '故宫博物院 新00045406'
TRANSCRIPTION = 'https://old.shuge.org/ebook/yan-qinli-bei/'
# Right to left, top to bottom. '?' is unresolved. A listed damaged
# cell has a checked transcription but cannot be used for comparison.
REVIEWED_PAGES = {
    16: '轉太子內直 監加崇賢館 學士宮廢出 補蔣王文學 弘文館學士 永徽元年三',
    17: '月???? 制曰具官君 學藝優敏宜 加獎擢乃拜 陳王屬學士 如故遷曹王',
    18: '友無何拜秘 書省著作郎 君與兄秘書 監師古禮部 侍郎相時齊 名監與君同',
    19: '時為崇賢弘 文館學士禮 部為天冊府 學士弟太子 通事舍人育 德又奉令於',
    20: '司經局校定 經史??? 太宗嘗圖畫 崇賢諸學士 命監為讃以 君與監兄弟',
    21: '不宜相褒述 乃命中書舍 人蕭鈞詩述 之曰依仁服 義懷文守一 履道自居下',
    22: '帷終日德彰 素里行成蘭 室鶴籥馳譽 龍樓委質當 代榮之六年 以後夫人兄',
    23: '中書令柳奭 親累貶夔州 都督府長史 明慶六年加 上護軍君安 時處順恬無',
    24: '慍色不幸遇 疾傾逝于府 之官舍既而 旋窆于京城 東南萬年縣 寧安鄉之鳳',
    25: '棲原先夫人 陳郡殷氏泉 柳夫人同合 祔焉禮也七 子昭甫晉王 曹王侍讀贈',
    26: '華州刺史事 具真卿所撰 神道碑敬仲 吏部郎中事 具劉子玄神 道碑殆庶無',
    27: '恤辟非少連 務滋皆著學 行以柳令外 甥不得仕進 孫元孫舉進 士考功員外',
    28: '劉奇特標牓 之名動海內 從調以書判 入高等者三 累遷太子舍 人屬???',
    29: '玄宗監國專 掌令畫滁沂 豪三州刺史 贈秘書監惟 貞頻以書判 入高等歷畿',
    30: '赤尉丞太子 文學薛王友 贈國子祭酒 太子少保德 業具陸據神 道碑會宗襄',
    31: '州參軍孝友 楚州司馬澄 左衛翊衛潤 倜儻涪城尉 曾孫春卿工 詞翰有風義',
    32: '明經拔萃犀 浦蜀二縣尉 故相國蘇頲 舉茂才又為 張敬忠劍南 節度判官偃',
    33: '師丞杲卿忠 烈有清識吏 幹累遷太常 丞攝常山太 守殺逆賊安 祿山將李欽',
    34: '湊開土門擒 其心手何千 年高邈遷衛 尉卿兼御史 中丞城守陷 賊東京遇害',
    35: '楚毒參下詈 言不絕贈太 子太保謚曰 忠曜卿工詩 善草隸十六 以詞學直崇',
    36: '文館淄川司 馬旭卿善草 書胤山令茂 曾訥言敏行 頗工篆籀犍 為司馬闕疑',
    37: '仁孝善詩春 秋杭州參軍 允南工詩人 皆諷誦之善 草隸書判頻 入等第歷左',
    38: '補闕殿中侍 御史三為郎 官國子司業 金鄉男喬卿 仁厚有吏材 富平尉真長',
    39: '耿介舉明經 幼輿敦雅有 醞藉通班漢 書左清道率 府兵曹真卿 舉進士校書',
    40: '郎舉文詞秀 逸醴泉尉黜 陟使王鉷以 清白名聞七 為憲官九為 省官薦為節',
    41: '度採訪觀察 使魯郡公允 臧敦實有吏 能舉縣令宰 延昌四為御 史充太尉郭',
    42: '子儀判官江 陵少尹荊南 行軍司馬長 卿晉卿邠卿 充國質多無 祿早世名卿',
    43: '倜佶伋倫並 為武官玄孫 紘通義尉沒 于蠻泉明孝 義有吏道父 開土門佐其',
    44: '謀彭州司馬 威明邛州司 馬季明子幹 沛詡頗泉明 男誕及君外 曾孫沈盈盧',
    45: '逖並為逆賊 所害俱蒙贈 五品京官濬 好屬文翹華 正?並早夭 熲好五言校',
    46: '書郎頲仁孝 方正明經大 理司直充張 萬頃嶺南營 田判官顗鳳 翔參軍頍通',
    47: '悟頗善隸書 太子洗馬鄭 王府司馬並 不幸短命通 明好屬文項 城尉翽溫江',
    57: '闕遺銘曰 忽驚列岫曉?遍?',
    58: '雪洗盡?嵐昏',
}
BLANK_CELLS = {17: {2, 3, 4, 5}, 20: {8, 9, 10}, 28: {28, 29, 30}}
DAMAGED_CELLS = {
    16: {11, 12, 13}, 17: {20, 21}, 18: {28, 29}, 20: {7},
    21: {14, 15, 16, 17}, 22: {22, 23, 24, 25}, 23: {9, 30},
    24: {1, 2}, 25: {7, 8, 9}, 26: {16}, 27: {23},
    30: {7, 26}, 31: {14}, 32: {22}, 33: {1, 30}, 35: {8},
    36: {16}, 37: {24}, 39: {2}, 40: {10}, 41: {18}, 42: {26},
}


def normalize_crop(raw):
    gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
    _, labels, stats, _ = cv2.connectedComponentsWithStats((gray >= 178).astype('uint8'))
    keep = stats[:, cv2.CC_STAT_AREA] >= 16
    keep[0] = False
    for component, (x, y, w, h, area) in enumerate(stats[1:], 1):
        touches = x == 0 or y == 0 or x + w == gray.shape[1] or y + h == gray.shape[0]
        if touches and area < 95:
            keep[component] = False
    ink = (255 - 255 * keep[labels]).astype('uint8')
    padded = cv2.copyMakeBorder(ink, 6, 6, 6, 6, cv2.BORDER_CONSTANT, value=255)
    enlarged = cv2.resize(padded, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    return cv2.cvtColor(enlarged, cv2.COLOR_GRAY2BGR)


def main():
    cv2.setNumThreads(1)
    root = ROOT / 'data' / 'references'
    source = root / 'source-yan-qinli-dpm'
    index = root / 'numbered-glyphs.json'
    library = Library(root)
    entries = json.loads(index.read_text('utf-8'))
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    for path in (index, library.db):
        shutil.copy2(path, path.with_suffix(path.suffix + f'.pre-reviewed-pages-{stamp}.bak'))
    imported = {}
    for page, line in REVIEWED_PAGES.items():
        rows = sorted((entry for entry in entries if entry['page'] == page), key=lambda entry: entry['number'])
        characters = ''.join(line.split())
        if len(rows) != len(characters):
            raise ValueError(f'册页 {page} 的编号和释文长度不一致')
        page_path = source / f'{page:02}.jpg'
        digest = hashlib.sha256(page_path.read_bytes()).hexdigest()
        if any(entry['page_sha256'] != digest for entry in rows):
            raise ValueError(f'册页 {page} 原图校验失败')
        image = read_image(page_path)
        imported[page] = 0
        for cell, (entry, char) in enumerate(zip(rows, characters), 1):
            if entry.get('ref_id'):
                continue
            if char == '?':
                if cell in BLANK_CELLS.get(page, ()):
                    entry['review'] = 'damaged_or_blank'
                elif page >= 57:
                    entry['review'] = 'fragment_unconfirmed'
                continue
            x, y, right, bottom = entry['bbox_xyxy']
            bbox = (x, y, right - x, bottom - y)
            fragment = page == 58 or (page == 57 and cell > 4)
            entry.update(character=char, bbox_xywh=list(bbox))
            if fragment:
                entry['passage_excluded'] = True
            else:
                entry['transcription_source'] = TRANSCRIPTION
            raw = image[y:bottom, x:right]
            normalized = normalize_crop(raw)
            if cell in DAMAGED_CELLS.get(page, ()) or geometry(normalized)['警告']:
                entry['review'] = 'text_checked_crop_unusable'
                continue
            caption = f'{EDITION} · 册页{page} · {entry["position"]}'
            rid = library.add(entry['work'], char, caption, normalized, edition=EDITION,
                              page_label=str(page), bbox=bbox, original_sha256=digest,
                              license_status='馆藏公开图，本机参考', polarity='white-on-black')
            original = root / (rid + '-original.png')
            save_image(original, raw)
            entry.update(ref_id=rid, review='fragment_visual' if fragment else 'text_checked',
                         crop_sha256=hashlib.sha256(original.read_bytes()).hexdigest())
            imported[page] += 1
    temporary = index.with_suffix('.tmp')
    temporary.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + '\n', 'utf-8')
    temporary.replace(index)
    print(imported)


if __name__ == '__main__':
    main()

