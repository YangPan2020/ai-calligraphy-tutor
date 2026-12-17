import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from calligraphy_tutor.numbered_reference import numbered_index, read_numbered_entries
from calligraphy_tutor.passage_match import load_passage_entries


class NumberedEditionTests(unittest.TestCase):
    def test_picker_and_passage_read_the_selected_work(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            library = SimpleNamespace(root=root)
            works = [('颜勤礼碑','唐'),('自书告身帖','勑'),('竹山堂连句','竹')]
            for work, char in works:
                path = numbered_index(root,work)
                path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps([dict(number=1,character=char,work=work)]), 'utf-8')
            for work, char in works:
                self.assertEqual(read_numbered_entries(library,work)[0]['character'],char)
                self.assertEqual(load_passage_entries(root,work)[0]['character'],char)

    def test_uninstalled_work_never_uses_the_qinli_index(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            numbered_index(root,'颜勤礼碑').write_text('[]','utf-8')
            self.assertEqual(load_passage_entries(root,'竹山堂连句'),[])
            with self.assertRaisesRegex(ValueError,'竹山堂连句'):
                read_numbered_entries(SimpleNamespace(root=root),'竹山堂连句')
