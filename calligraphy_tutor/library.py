"""User-curated references; no claims of authenticity."""
import sqlite3, hashlib, uuid, json
from contextlib import closing
from pathlib import Path
from .profiles import get_profile
from .engine import read_image,save_image
class Library:
    def __init__(self,root):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True);self.db=self.root/'references.sqlite'
        preferred = self.root/'preferred-editions.json'
        self.preferred_editions = json.loads(preferred.read_text('utf-8')) if preferred.is_file() else {}
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute('CREATE TABLE IF NOT EXISTS refs(id TEXT PRIMARY KEY,profile TEXT,char TEXT,source TEXT,file TEXT,sha256 TEXT)')
            connection.execute("""CREATE TABLE IF NOT EXISTS reference_metadata (
                ref_id TEXT PRIMARY KEY REFERENCES refs(id), edition TEXT,
                page_label TEXT, bbox TEXT, original_sha256 TEXT, license_status TEXT,
                polarity TEXT, user_confirmed INTEGER NOT NULL
            )""")
            connection.execute('CREATE INDEX IF NOT EXISTS refs_exact ON refs(profile,char)')

    def add(self,work,char,source,img,*,edition=None,page_label=None,bbox=None,
            original_sha256=None,license_status=None,polarity=None,user_confirmed=True):
        profile=get_profile(work)
        if len(char)!=1 or not source.strip():raise ValueError('参考入库需要单字及来源/页码')
        if bbox is not None and (len(bbox)!=4 or min(bbox[:2])<0 or min(bbox[2:])<=0):
            raise ValueError('参考图裁剪坐标无效')
        rid=uuid.uuid4().hex
        file=rid+'.jpg'
        path=self.root/file
        save_image(path,img)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute('PRAGMA foreign_keys=ON')
            connection.execute('INSERT INTO refs VALUES(?,?,?,?,?,?)',(rid,profile['id'],char,source,file,digest))
            connection.execute('INSERT INTO reference_metadata VALUES(?,?,?,?,?,?,?,?)',(
                rid,edition,page_label,json.dumps(bbox) if bbox is not None else None,
                original_sha256,license_status,polarity,int(user_confirmed)))
        return rid

    def confirm_edition_entries(self, work, edition, reference_ids):
        """Retire superseded crops after the numbered edition is published."""
        profile = get_profile(work)['id']
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute(
                """UPDATE reference_metadata SET user_confirmed=0 WHERE edition=?
                   AND ref_id IN (SELECT id FROM refs WHERE profile=?)""",
                (edition,profile),
            )
            connection.executemany(
                "UPDATE reference_metadata SET user_confirmed=1 WHERE edition=? AND ref_id=?",
                ((edition,rid) for rid in reference_ids),
            )

    def find(self,work,char):
        profile = get_profile(work)['id']
        edition = self.preferred_editions.get(profile)
        with closing(sqlite3.connect(self.db)) as connection:
            return connection.execute(
                '''SELECT refs.id, refs.source
                   FROM refs LEFT JOIN reference_metadata AS metadata ON metadata.ref_id=refs.id
                   WHERE profile=? AND char=?
                   AND (metadata.user_confirmed=1 OR metadata.user_confirmed IS NULL)
                   AND (? IS NULL OR metadata.edition=?)
                   ORDER BY refs.rowid DESC''',
                (profile,char,edition,edition),
            ).fetchall()
    def load(self,rid):
        with closing(sqlite3.connect(self.db)) as c, c:r=c.execute('SELECT source,file,sha256 FROM refs WHERE id=?',(rid,)).fetchone()
        if not r:raise ValueError('参考不存在')
        source,file,digest=r
        path=(self.root/file).resolve()
        if path.parent != self.root.resolve():raise ValueError("参考文件路径无效")
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:raise ValueError('参考文件校验失败')
        return read_image(path),source
