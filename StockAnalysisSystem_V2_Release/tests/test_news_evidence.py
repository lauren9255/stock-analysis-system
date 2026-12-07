"""Offline evidence repair tests. Gemini calls are mocked; no network access."""
import unittest
from unittest.mock import patch
from backend.news import news_ai


def article(aid, content):
    return {'article_id': aid, 'content': content}


def row(aid, evidence):
    return dict(article_id=aid, summary='模擬摘要', event_status='媒體報導',
                event_date=None, source_type='媒體報導', direction='利多',
                impact='中', direct_impact='直接', time_horizon='未明',
                already_reflected='未知', reason='模擬理由', potential_risk='模擬風險',
                uncertainty='模擬不確定性', evidence=evidence)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.articles=[article('N01','The company confirmed a new order.'),
                       article('N02','公司公告新增訂單，金額尚未揭露。')]
        self.calls=[]

    def run_case(self, first, repair=None):
        def mocked(prompt, data, validator):
            self.calls.append([a['article_id'] for a in data['articles']])
            answer=first if len(self.calls)==1 else repair
            if isinstance(answer, Exception):
                raise answer
            result={'articles':answer, 'overall_analysis':'模擬總結'}
            validator(result)
            return result
        with patch.object(news_ai, 'call_gemini', side_effect=mocked):
            return news_ai.analyze_selected_batch('2454','聯發科',self.articles)

    def test_valid_no_retry(self):
        r=self.run_case([row('N01','The company confirmed a new order.'),row('N02','公司公告新增訂單')])
        self.assertEqual(len(self.calls),1)
        self.assertTrue(all(x['evidence_verified'] for x in r['articles']))

    def test_targeted_repair(self):
        r=self.run_case([row('N01','The company confirmed a new order.'),row('N02','公司公告新增大量訂單')],
                        [row('N02','公司公告新增訂單，金額尚未揭露。')])
        self.assertEqual(self.calls,[['N01','N02'],['N02']])
        self.assertTrue(all(x['evidence_verified'] for x in r['articles']))
        self.assertEqual(r['analysis_mode'],'evidence_repaired')
        self.assertNotEqual(r['overall_analysis'],'模擬總結')

    def test_still_invalid(self):
        r=self.run_case([row('N01','The company confirmed a new order.'),row('N02','公司新增訂單')],
                        [row('N02','公司新增訂單')])
        self.assertEqual(len(self.calls),2)
        self.assertFalse(r['articles'][1]['evidence_verified'])

    def test_service_failure(self):
        r=self.run_case([row('N01','The company confirmed a new order.'),row('N02','公司新增訂單')],
                        news_ai.AIServiceUnavailable('mock 503'))
        self.assertFalse(r['articles'][1]['evidence_verified'])
        self.assertEqual(len(self.calls),2)

    def test_wrong_article_rejected(self):
        r=self.run_case([row('N01','公司公告新增訂單'),row('N02','公司公告新增訂單')],
                        [row('N01','公司公告新增訂單')])
        self.assertFalse(r['articles'][0]['evidence_verified'])
        self.assertEqual(self.calls,[['N01','N02'],['N01']])

    def test_whitespace_allowed_not_rewording(self):
        r=self.run_case([row('N01','The company\nconfirmed a new order.'),row('N02','公司公告新增訂單。')],
                        [row('N02','公司公告新增訂單。')])
        self.assertTrue(r['articles'][0]['evidence_verified'])
        self.assertFalse(r['articles'][1]['evidence_verified'])


if __name__=='__main__':
    unittest.main(verbosity=2)
