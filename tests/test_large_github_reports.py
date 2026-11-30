import json,unittest
from github_json import read_json
class LargeReportTests(unittest.TestCase):
 def test_large_raw_report_retains_existing_receipts(self):
  state=dict(uploaded={'Store':{'sha256':'verified'}},audit804_results={'padding':'x'*(1024*1024+1)})
  def gh(*args):
   self.assertEqual(args[-1],'Accept: application/vnd.github.raw+json');return json.dumps(state)
  self.assertEqual(read_json(gh,'repos/owner/repo/contents/latest.json?ref=reports'),state)
 def test_metadata_empty_content_never_resets_report(self):
  with self.assertRaises(ValueError):read_json(lambda *a:json.dumps(dict(encoding='none',content='')),'path')
 def test_invalid_or_missing_raw_report_is_not_empty_success(self):
  for payload in ['', '[]', 'not-json']:
   with self.subTest(payload=payload),self.assertRaises(ValueError):read_json(lambda *a:payload,'path')
  def denied(*args):raise RuntimeError('HTTP 403')
  with self.assertRaises(RuntimeError):read_json(denied,'path')

 def test_drive_progress_larger_than_research_limit_round_trips(self):
  from source_research import report_payload
  state={'uploaded': {'Store': {'sha256': 'verified'}},
         'audit804_results': {'Store': {'notes': 'x' * (2 * 1024 * 1024)}}}
  payload=report_payload(state,'drive-sync-reports')
  self.assertEqual(read_json(lambda *args:payload.decode(),'path'),state)
  with self.assertRaisesRegex(ValueError,'bounded public fixture'):
   report_payload(state,'source-research')

 def test_drive_publisher_and_reader_enforce_the_same_limit(self):
  from github_json import MAX_REPORT_BYTES
  from source_research import report_payload
  state={'notes':'x' * MAX_REPORT_BYTES}
  with self.assertRaisesRegex(ValueError,'bounded reader'):
   report_payload(state,'drive-sync-reports')
