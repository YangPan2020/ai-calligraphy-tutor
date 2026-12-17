import tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
import cv2,numpy as np
from calligraphy_tutor.engine import geometry,evaluate,pick_frames
from calligraphy_tutor.profiles import WORKS,get_profile
class Tests(unittest.TestCase):
    def test_cancelled_ollama_stream_closes_response(self):
        from threading import Event
        from unittest.mock import MagicMock
        from calligraphy_tutor.vision_adapter import LocalVisionAdapter

        cancel = Event()
        client = MagicMock()
        response = client.post.return_value.__enter__.return_value
        response.status_code = 200

        def chunks(**_):
            yield b'{"message":{"content":"first"}}'
            cancel.set()
            yield b'{"message":{"content":"second"}}'

        response.iter_lines.side_effect = chunks
        with self.assertRaises(InterruptedError):
            LocalVisionAdapter('ollama').generate(client, 'qwen3-vl:4b-instruct', [], cancel=cancel)
        client.post.return_value.__exit__.assert_called_once()
        payload = client.post.call_args.kwargs['json']
        self.assertTrue(payload['stream'])
        self.assertEqual(payload['options']['num_thread'], 4)

    def setUp(self):
        self.img=np.full((200,200,3),255,np.uint8);cv2.line(self.img,(40,100),(160,100),(0,0,0),12);cv2.line(self.img,(100,40),(100,160),(0,0,0),12)
    def test_geometry(self):
        g=geometry(self.img);self.assertAlmostEqual(g['宽高比'],1);self.assertAlmostEqual(g['墨迹外框内重心_xy'][0],.5,places=1)
    def test_blank(self):
        with self.assertRaises(ValueError):geometry(np.full_like(self.img,255))
    def test_sampling(self):self.assertEqual(pick_frames(list(range(10))),[0,3,6,9])
    def test_model_mock(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {'message': {'content': '模拟点评'}}
        with patch.dict('os.environ', clear=True), tempfile.TemporaryDirectory() as folder:
            result = evaluate(self.img, self.img, [(0,self.img)], '颜勤礼碑', '十', '测试',
                              folder, session=session)
            self.assertEqual(result['status'], 'MODEL_OUTPUT_UNREVIEWED')
            self.assertEqual(result['model'], 'qwen3-vl:4b-instruct')
            self.assertEqual(session.post.call_args.args[0], 'http://127.0.0.1:11434/api/chat')
            self.assertTrue(Path(folder,'report.json').exists())
            self.assertEqual(len(result['evidence']), 4)
    def test_rejects_unusable_reference_before_request(self):
        session = Mock()
        with tempfile.TemporaryDirectory() as folder:
            report = evaluate(self.img, np.full_like(self.img, 255), [],
                              '颜勤礼碑', '十', '测试', folder, session=session)
            self.assertEqual(report['status'], 'QUALITY_REJECTED')
            self.assertIn('参考', report['error'])
            self.assertEqual(report['reference_source'], '测试')
            session.post.assert_not_called()

    def test_qwen4_routes_through_native_vision_with_thinking_off(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value={'message':{'content':'{}'}}
        with patch.dict('os.environ', {'CALLIGRAPHY_ENGINE':'ollama'}), tempfile.TemporaryDirectory() as folder:
            evaluate(self.img,self.img,[],'颜勤礼碑','十','测试',folder,
                     model='qwen4:35b-a3b',session=session)
        args, kwargs = session.post.call_args
        self.assertEqual(args[0], 'http://127.0.0.1:11434/api/chat')
        self.assertFalse(kwargs['json']['think'])
        self.assertEqual(kwargs['json']['options']['draft_num_predict'], 0)
        self.assertTrue(kwargs['json']['options']['use_mmap'])
        self.assertEqual(kwargs['json']['options']['num_ctx'], 4096)
        self.assertEqual(len(kwargs['json']['messages'][1]['images']), 3)

    def test_qwen4_requests_concise_but_evidence_based_review(self):
        session = Mock()
        session.post.return_value.status_code = 200
        session.post.return_value.json.return_value = {'message': {'content': '{}'}}
        with patch.dict('os.environ', {'CALLIGRAPHY_ENGINE': 'ollama'}), tempfile.TemporaryDirectory() as folder:
            evaluate(self.img, self.img, [], '颜勤礼碑', '十', '测试', folder,
                     model='qwen4:35b-a3b', session=session)
        payload = session.post.call_args.kwargs['json']
        prompt = payload['messages'][1]['content']
        self.assertIn('只写最值得改的一处', prompt)
        self.assertIn('不重复量化指标', prompt)
        self.assertIn('next_exercise', payload['format']['required'])
        self.assertEqual(len(payload['messages'][1]['images']), 3)

    def test_model_failure(self):
        s=Mock();s.post.side_effect=RuntimeError('offline')
        with tempfile.TemporaryDirectory() as d:self.assertEqual(evaluate(self.img,None,[],'颜勤礼碑','十','',d,session=s)['status'],'MODEL_FAILED')
    def test_profile_selection(self):
        for work, medium in (
            ('赵孟頫行书洛神赋卷', '纸本墨迹'),
            ('赵孟頫行书临兰亭序卷', '绢本墨迹'),
            ('赵孟頫行书闲居赋卷', '纸本墨迹'),
            ('赵孟頫赤壁赋', '纸本墨迹'),
            ('赵孟頫后赤壁赋', '纸本墨迹'),
            ('九成宫醴泉铭', '南宋碑刻拓本'),
            ('智永真书千字文', '宋代碑刻拓本'),
        ):
            with self.subTest(work=work):
                self.assertIn(work, WORKS)
                self.assertEqual(get_profile(work)['medium'], medium)
        self.assertEqual(get_profile('颜勤礼碑')['medium'],'碑刻拓本')
        self.assertNotEqual(get_profile('颜勤礼碑')['focus'],get_profile('自书告身帖')['focus'])
    def test_planned_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):evaluate(self.img,None,[],'赵孟頫楷书（待指定帖本）','十','',d)
    def test_profile_trace(self):
        s=Mock();s.post.return_value.status_code=200;s.post.return_value.json.return_value={'choices':[{'message':{'content':'模拟点评'}}]}
        with patch.dict('os.environ', {'CALLIGRAPHY_ENGINE': 'llama.cpp'}), tempfile.TemporaryDirectory() as d:
            r=evaluate(self.img,None,[],'自书告身帖','十','',d,session=s)
            self.assertEqual(r['profile']['id'],'yan_gaoshen')
            self.assertNotIn('yan_gaoshen',s.post.call_args.kwargs['json']['messages'][1]['content'][0]['text'])
        with patch.dict('os.environ', {'CALLIGRAPHY_ENGINE': 'llama.cpp'}), tempfile.TemporaryDirectory() as d:
            evaluate(self.img,self.img,[],'自书告身帖','十','',d,session=s)
            self.assertIn('yan_gaoshen',s.post.call_args.kwargs['json']['messages'][1]['content'][0]['text'])
if __name__=='__main__':unittest.main()
