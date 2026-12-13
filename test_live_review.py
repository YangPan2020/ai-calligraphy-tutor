import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from engine import evaluate
from scripts.tutor_smoke import glyph


class LiveReviewTests(TestCase):
    def test_confirmed_qinli_live_uses_two_images_and_compact_style_rules(self):
        output = {'target_check': '能辨作中。', 'strengths': [], 'issues': [{
            'location': '中竖下段', 'observation': '中竖下端较短。',
            'comparison': '原帖中竖露出口框较多。', 'uncertainty': '仅看轮廓。',
            'suggestion': '下段写长一点。', 'evidence_ids': ['F', 'R']}],
            'next_exercise': {'focus': '中竖下段', 'steps': ['以口框底边为界，写长露出的竖段。'],
                              'success_check': '核对竖段露出口框的相对长度。'}, 'limitations': []}
        adapter = Mock()
        adapter.generate.return_value = json.dumps(output, ensure_ascii=False)
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            result = evaluate(glyph(190), glyph(171), [], '颜勤礼碑', '中', '测试', folder,
                              adapter=adapter, live_review=True)
            self.assertEqual(result['status'], 'MODEL_REPORT_VALIDATED')
            self.assertEqual([e['id'] for e in result['evidence']], ['F', 'R'])
            self.assertTrue((folder / 'comparison.jpg').is_file())
            self.assertEqual(result['review_path'], 'qinli-live')
            self.assertEqual(result['model_attempts'], 1)
            _, _, messages = adapter.generate.call_args.args
            prompt = messages[1]['content'][0]['text']
            self.assertIn('横画常较轻', prompt)
            self.assertIn('字内布白', prompt)
            self.assertNotIn('墨迹内距离中位数', prompt)
            self.assertLess(adapter.generate.call_args.kwargs['max_tokens'], 1200)

    def test_without_reference_live_never_applies_same_glyph_style_contract(self):
        adapter = Mock()
        adapter.generate.return_value = '{}'
        with TemporaryDirectory() as directory:
            result = evaluate(glyph(190), None, [], '颜勤礼碑', '中', '', directory,
                              adapter=adapter, live_review=True)
        self.assertEqual([e['id'] for e in result['evidence']], ['F'])
        self.assertNotIn('max_tokens', adapter.generate.call_args.kwargs)
