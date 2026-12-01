"""離線驗證逐站下載、重試與舊進度接續，不連線至 Overpass。"""
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch_recommendation_data as fetch


def response(*ids):
    return {'osm3s': {'timestamp_osm_base': '2026-12-01T00:00:00Z'},
            'elements': [{'type': 'node', 'id': i, 'lat': 25., 'lon': 121.,
                          'tags': {'name': f'Place {i}', 'amenity': 'restaurant'}} for i in ids]}


class WriteJsonTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='mrt-write-test-')
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'download_progress.json'
        self.path.write_text('{"old": true}', encoding='utf-8')
        self.before = self.path.read_bytes()
        output = patch('sys.stdout', new_callable=io.StringIO)
        output.start()
        self.addCleanup(output.stop)

    def test_temporary_lock_retries_and_does_not_touch_legacy_tmp(self):
        leftover = self.path.with_suffix('.json.tmp')
        leftover.write_text('previous temporary data', encoding='utf-8')
        replace = Path.replace
        attempts = []

        def locked_replace(temporary, target):
            attempts.append(temporary)
            self.assertEqual(self.path.read_bytes(), self.before)
            if len(attempts) < 3:
                raise PermissionError(13, 'file in use')
            return replace(temporary, target)

        with patch.object(Path, 'replace', autospec=True, side_effect=locked_replace), \
                patch.object(fetch.time, 'sleep') as sleep:
            fetch.write_json(self.path, {'new': True})
        self.assertEqual(fetch.read_json(self.path), {'new': True})
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [0.2, 0.5])
        self.assertEqual(leftover.read_text(encoding='utf-8'), 'previous temporary data')
        self.assertFalse(attempts[0].exists())

    def test_persistent_lock_preserves_original_and_new_temporary_data(self):
        with patch.object(Path, 'replace', side_effect=PermissionError(13, 'file in use')) as replace, \
                patch.object(fetch.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, '原檔未替換'):
                fetch.write_json(self.path, {'new': True})
        self.assertEqual(replace.call_count, 6)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], list(fetch.WRITE_RETRY_DELAYS))
        self.assertEqual(self.path.read_bytes(), self.before)
        temporary = list(self.path.parent.glob('download_progress.json.*.tmp'))
        self.assertEqual(len(temporary), 1)
        self.assertEqual(fetch.read_json(temporary[0]), {'new': True})

    def test_invalid_json_does_not_replace_progress(self):
        with self.assertRaises(ValueError):
            fetch.write_json(self.path, {'invalid': float('nan')})
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(list(self.path.parent.glob('*.tmp')), [])


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.output = patch('sys.stdout', new_callable=io.StringIO)
        self.output.start()
        self.addCleanup(self.output.stop)

    def test_python_http_retry_uses_three_delays(self):
        errors = [HTTPError('https://example.test', 502, 'bad gateway', {}, None) for _ in range(3)]
        with patch.object(fetch, 'urlopen', side_effect=[*errors, io.BytesIO(json.dumps(response(1)).encode())]) as send, \
                patch.object(fetch.time, 'sleep') as sleep:
            self.assertEqual(fetch.download('query', 'https://example.test'), response(1))
        self.assertEqual(send.call_count, 4)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [30, 60, 60])

    def test_windows_http_failure_also_retries(self):
        calls = []

        def invoke(_command, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                error = json.dumps({'status': 504, 'message': 'gateway timeout', 'retry_after': ''}).encode()
                return SimpleNamespace(returncode=1, stderr=error)
            Path(kwargs['env']['MRT_IMPORT_RESPONSE']).write_bytes(json.dumps(response(2)).encode())
            return SimpleNamespace(returncode=0, stderr=b'')

        with patch.object(fetch.subprocess, 'run', side_effect=invoke), patch.object(fetch.time, 'sleep') as sleep:
            self.assertEqual(fetch.download('query', 'https://example.test', True), response(2))
        self.assertEqual(len(calls), 2)
        sleep.assert_called_once_with(30)

    def test_timeout_stops_after_initial_attempt_and_three_retries(self):
        with patch.object(fetch, 'download_once', side_effect=subprocess.TimeoutExpired('powershell', 60)) as send, \
                patch.object(fetch.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, '4 次'):
                fetch.download('query', 'https://example.test', True)
        self.assertEqual(send.call_count, 4)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [30, 60, 60])

    def test_server_retry_after_is_respected(self):
        error = HTTPError('https://example.test', 429, 'busy', {'Retry-After': '75'}, None)
        with patch.object(fetch, 'download_once', side_effect=[error, response(1)]), \
                patch.object(fetch.time, 'sleep') as sleep:
            fetch.download('query', 'https://example.test')
        sleep.assert_called_once_with(75)

    def test_bad_query_is_not_retried(self):
        error = HTTPError('https://example.test', 400, 'bad query', {}, None)
        with patch.object(fetch, 'download_once', side_effect=error) as send, patch.object(fetch.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'HTTP 400'):
                fetch.download('query', 'https://example.test')
        self.assertEqual(send.call_count, 1)
        sleep.assert_not_called()

    def test_partial_response_is_not_accepted(self):
        partial = {'elements': [], 'remark': 'runtime timeout'}
        replies = [io.BytesIO(json.dumps(d).encode()) for d in (partial, response(1))]
        with patch.object(fetch, 'urlopen', side_effect=replies), patch.object(fetch.time, 'sleep') as sleep:
            self.assertEqual(fetch.download('query', 'https://example.test'), response(1))
        sleep.assert_called_once_with(30)


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix='mrt-fetch-test-')
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'mrt_excel').mkdir()
        (self.root / 'imports').mkdir()
        for patcher in (patch.object(fetch, 'ROOT', self.root), patch.object(fetch.time, 'sleep'),
                        patch('sys.stdout', new_callable=io.StringIO), patch('sys.stderr', new_callable=io.StringIO)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def stations(self, count):
        path = self.root / 'mrt_excel' / 'stops.csv'
        path.write_text('stop_id,stop_name,lat,lon,line_id\n'+''.join(
            f'B{i},Station{i},25,{121+i*.001},BL\n' for i in range(count)), encoding='utf-8')
        with path.open(encoding='utf-8') as handle:
            rows = [{'stop_id': r['stop_id'], 'name': r['stop_name'], 'line_id': r['line_id'],
                     'lat': float(r['lat']), 'lon': float(r['lon'])} for r in csv.DictReader(handle)]
        return rows, hashlib.sha256(path.read_bytes()).hexdigest()

    def legacy_folder(self, stations, checksum):
        folder = self.root / 'imports' / 'taipei_places_legacy'
        (folder / 'batches').mkdir(parents=True)
        saved = folder / 'batches' / '001.json'
        fetch.write_json(saved, response(1))
        plan = {'stations': stations, 'radius_m': 2000, 'endpoint': fetch.ENDPOINT,
                'queries': [fetch.make_batch_query(b, 2000) for b in fetch.station_batches(stations, 6)],
                'stops_sha256': checksum}
        fetch.write_json(folder / 'download_progress.json', {
            'started_at': '2026-12-01T00:00:00+08:00', 'status': 'incomplete', 'plan': plan,
            'batches': {'1': {'status': 'complete', 'count': 1,
                              'sha256': hashlib.sha256(saved.read_bytes()).hexdigest(),
                              'endpoint': fetch.ENDPOINT}}})
        return folder

    def test_legacy_six_centers_are_reused_without_double_counting(self):
        stations, checksum = self.stations(7)
        folder = self.legacy_folder(stations, checksum)
        original = (folder / 'batches' / '001.json').read_bytes()
        with patch.object(fetch, 'download', return_value=response(1, 2)) as send:
            self.assertEqual(fetch.main(['--all-stations', '--resume', str(folder)]), 0)
        self.assertEqual(send.call_count, 1)
        self.assertEqual((folder / 'batches' / '001.json').read_bytes(), original)
        report = fetch.read_json(folder / 'fetch_report.json')
        self.assertEqual(report['all_stations']['center_count'], 7)
        self.assertEqual(report['all_stations']['reused_legacy_batches'], 1)
        self.assertEqual(report['all_stations']['raw_response_count'], 2)
        self.assertEqual(report['all_stations']['overlap_duplicates_removed'], 1)
        self.assertEqual(report['raw_element_count'], 2)
        self.assertEqual(fetch.read_json(folder / 'download_progress.json')['status'], 'complete')

    def test_cached_centers_do_not_rewrite_unchanged_progress(self):
        stations, checksum = self.stations(6)
        folder = self.legacy_folder(stations, checksum)
        args = SimpleNamespace(resume=folder, radius=2000, endpoint=fetch.ENDPOINT, windows_https=False)
        with patch.object(fetch, 'write_json', wraps=fetch.write_json) as write, \
                patch.object(fetch, 'download') as send:
            fetch.fetch_all_stations(args)
        send.assert_not_called()
        self.assertEqual(write.call_count, 1)
        self.assertEqual(write.call_args.args[0], folder / 'download_progress.json')

    def test_failures_continue_and_resume_only_retries_failed_centers(self):
        self.stations(4)
        with patch.object(fetch, 'download', side_effect=[RuntimeError('offline')]*3+[response(4)]) as send:
            self.assertEqual(fetch.main(['--all-stations']), 1)
        self.assertEqual(send.call_count, 4)
        folder = next((self.root / 'imports').glob('taipei_places_*'))
        manifest = fetch.read_json(folder / 'download_progress.json')
        self.assertEqual(manifest['batches']['4']['status'], 'complete')
        self.assertEqual([s['stop_id'] for s in manifest['failed_stations']], ['B0', 'B1', 'B2'])
        self.assertFalse((folder / 'RestaurantCandidates.json').exists())
        with patch.object(fetch, 'download', return_value=response(1)) as send:
            self.assertEqual(fetch.main(['--all-stations', '--resume', str(folder)]), 0)
        self.assertEqual(send.call_count, 3)
        self.assertEqual(fetch.read_json(folder / 'download_progress.json')['failed_stations'], [])

    def test_invalid_legacy_cache_is_redownloaded(self):
        stations, checksum = self.stations(7)
        folder = self.legacy_folder(stations, checksum)
        (folder / 'batches' / '001.json').write_text('{}', encoding='utf-8')
        with patch.object(fetch, 'download', return_value=response(1)) as send:
            self.assertEqual(fetch.main(['--all-stations', '--resume', str(folder)]), 0)
        self.assertEqual(send.call_count, 7)

    def test_interrupt_keeps_successful_center(self):
        self.stations(3)
        with patch.object(fetch, 'download', side_effect=[response(1), KeyboardInterrupt()]):
            self.assertEqual(fetch.main(['--all-stations']), 1)
        folder = next((self.root / 'imports').glob('taipei_places_*'))
        self.assertEqual(fetch.read_json(folder / 'download_progress.json')['status'], 'interrupted')
        with patch.object(fetch, 'download', return_value=response(2)) as send:
            self.assertEqual(fetch.main(['--all-stations', '--resume', str(folder)]), 0)
        self.assertEqual(send.call_count, 2)

    def test_changed_radius_rejected_without_changing_saved_progress(self):
        stations, checksum = self.stations(7)
        folder = self.legacy_folder(stations, checksum)
        before = (folder / 'download_progress.json').read_bytes()
        with patch.object(fetch, 'download') as send:
            self.assertEqual(fetch.main(['--all-stations', '--radius', '1500', '--resume', str(folder)]), 1)
        send.assert_not_called()
        self.assertEqual((folder / 'download_progress.json').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
