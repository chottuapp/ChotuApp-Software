import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from grocery_live_delivery import UPDATE_INTERVAL_SECONDS, audit_preview, deliver


class GroceryLiveDeliveryTests(unittest.TestCase):
    def test_recent_publication_does_not_read_or_send_another_workbook(self):
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            (data / 'grocery-live-delivery.json').write_text(json.dumps({'attempt_epoch': 1800}))
            (data / 'grocery-live-source.json').write_text('unused')
            with patch('grocery_live_delivery.time.time', return_value=1800 + UPDATE_INTERVAL_SECONDS - 1), \
                 patch('grocery_live_delivery.drive_command') as drive:
                deliver(data)
            drive.assert_not_called()

    def test_workbook_level_failure_is_never_uploaded_as_a_preview(self):
        report = {'status': 'hold', 'findings': [{'product_id': None, 'issues': ['identity failure']}]}
        with patch('grocery_live_delivery.process'), patch('grocery_live_delivery.audit', return_value=report), \
             patch('grocery_live_delivery.apply') as remove:
            path, result = audit_preview(Path('source.xlsx'), Path('checked.xlsx'), {}, Path('.'))
        self.assertIsNone(path)
        self.assertEqual(result, report)
        remove.assert_not_called()

    def test_worker_and_monitor_share_cloud_data_path(self):
        from chotu_groceries_source_support import live_grocery_source_path
        values = {'CLOUD_RUNNER_GROUP': 'active-naheed-categories', 'CHOTUAPP_CLOUD_DATA': '/tmp/fetch-data'}
        with patch.dict('os.environ', values):
            self.assertEqual(live_grocery_source_path(), Path('/tmp/fetch-data/grocery-live-source.json'))
        with patch.dict('os.environ', dict(values, CLOUD_RUNNER_GROUP='unrelated-store')):
            self.assertIsNone(live_grocery_source_path())
