"""Contract tests against the actual command line and a fresh temporary tree."""

import hashlib
import json
from pathlib import Path
from shutil import copytree
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


TOOL = Path(__file__).with_name('restore_drill.py')


class RestoreDrillTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.baseline = self.root / 'baseline'
        self.baseline.mkdir()
        (self.baseline / 'nested').mkdir()
        (self.baseline / 'nested/record.txt').write_bytes(b'abc')
        (self.baseline / 'empty.txt').touch()
        self.restored = self.root / 'restored'
        copytree(self.baseline, self.restored)
        self.manifest = self.root / 'manifest.json'
        self.html = self.root / 'report.html'
        self.report = self.root / 'report.json'

    def cli(self, expected, *args):
        proc = subprocess.run([sys.executable, str(TOOL), *map(str, args)],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, expected, f'{proc.stdout}\n{proc.stderr}')
        return proc

    def capture(self, expected=0):
        return self.cli(expected, 'capture', self.baseline, self.manifest)

    def verify(self, expected, html=None, report=None):
        return self.cli(expected, 'verify', self.restored, self.manifest,
                        '--html', html or self.html, '--json', report or self.report)

    def result(self):
        return json.loads(self.report.read_text(encoding='utf-8'))

    def link(self, target, link):
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except (OSError, NotImplementedError):
            self.skipTest('Symlinks not supported here')

    def test_pass_and_reference_digest(self):
        self.capture()
        self.verify(0)
        self.assertEqual(self.result()['result'], 'PASS')
        self.assertEqual(self.result()['counts']['match'], 2)
        expected_hash = hashlib.sha256(b'abc').hexdigest()
        self.assertEqual(self.result()['rows'][1]['baseline']['sha256'], expected_hash)
        self.assertIn('Restore drill: PASS', self.html.read_text(encoding='utf-8'))

    def test_changed_same_size_missing_and_extra(self):
        self.capture()
        (self.restored / 'nested/record.txt').write_bytes(b'xyz')
        (self.restored / 'empty.txt').unlink()
        (self.restored / 'extra.txt').write_bytes(b'abc')
        self.verify(1)
        rows = {r['path']: r for r in self.result()['rows']}
        self.assertEqual({name: row['status'] for name, row in rows.items()},
                         {'empty.txt': 'missing', 'extra.txt': 'extra', 'nested/record.txt': 'changed'})
        changed = rows['nested/record.txt']
        self.assertEqual(changed['baseline']['bytes'], changed['restored']['bytes'])
        self.assertNotEqual(changed['baseline']['sha256'], changed['restored']['sha256'])

    def test_missing_everything_is_review(self):
        self.capture()
        (self.restored / 'nested/record.txt').unlink()
        (self.restored / 'empty.txt').unlink()
        self.verify(1)
        self.assertEqual(self.result()['counts']['missing'], 2)

    def test_empty_baseline_rejected(self):
        (self.baseline / 'nested/record.txt').unlink()
        (self.baseline / 'empty.txt').unlink()
        self.capture(2)
        self.assertFalse(self.manifest.exists())

    def test_symlink_in_baseline_rejected(self):
        self.link(self.restored / 'nested/record.txt', self.baseline / 'pointer')
        self.capture(2)
        self.assertFalse(self.manifest.exists())

    def test_restored_symlink_does_not_count_as_match(self):
        self.capture()
        (self.restored / 'nested/record.txt').unlink()
        self.link(self.baseline / 'nested/record.txt', self.restored / 'nested/record.txt')
        self.link(self.baseline, self.restored / 'outside')
        self.verify(1)
        self.assertEqual(self.result()['counts']['unsupported'], 2)
        self.assertNotIn('outside/empty.txt', [row['path'] for row in self.result()['rows']])

    def test_rejects_root_symlink(self):
        self.capture()
        alias = self.root / 'alias'
        self.link(self.restored, alias)
        self.restored = alias
        self.verify(2)
        self.assertFalse(self.report.exists())

    def test_rejects_bad_manifest(self):
        for name, manifest in {
            'duplicate': '{"version":1,"version":1,"files":{}}',
            'path traversal': json.dumps({'version': 1, 'files': {'../outside': {'bytes': 0, 'sha256': 'a'*64}}}),
            'wrong type': json.dumps({'version': 1, 'files': {'known': {'bytes': True, 'sha256': 'a'*64}}}),
            'bad hash': json.dumps({'version': 1, 'files': {'known': {'bytes': 0, 'sha256': 'bad'}}}),
            'garbled': '{',
        }.items():
            with self.subTest(name=name):
                self.manifest.write_text(manifest, encoding='utf-8')
                self.verify(2)
                self.assertFalse(self.report.exists())

    def test_never_overwrites_or_writes_into_input(self):
        self.capture()
        before = self.manifest.read_bytes()
        self.capture(2)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.verify(2, html=self.restored / 'created.html')
        self.assertFalse((self.restored / 'created.html').exists())
        self.report.write_bytes(b'old evidence')
        self.verify(2)
        self.assertEqual(self.report.read_bytes(), b'old evidence')
        self.assertFalse(self.html.exists())

    def test_output_is_byte_reproducible(self):
        self.capture()
        self.verify(0)
        other_html, other_json = self.root / 'other.html', self.root / 'other.json'
        self.verify(0, other_html, other_json)
        self.assertEqual(self.html.read_bytes(), other_html.read_bytes())
        self.assertEqual(self.report.read_bytes(), other_json.read_bytes())

    def test_special_filename_is_escaped_in_html(self):
        self.capture()
        (self.restored / 'invoice & notes.txt').touch()
        self.verify(1)
        self.assertIn('invoice &amp; notes.txt', self.html.read_text(encoding='utf-8'))
        self.assertIn('invoice & notes.txt', [row['path'] for row in self.result()['rows']])

    def test_hashes_across_buffer_boundary(self):
        large = b'A' * (1048576 + 3)
        (self.baseline / 'large.txt').write_bytes(large)
        (self.restored / 'large.txt').write_bytes(large[:-1] + b'B')
        self.capture()
        self.verify(1)
        self.assertEqual(self.result()['rows'][0]['baseline']['sha256'], hashlib.sha256(large).hexdigest())
        self.assertEqual(self.result()['rows'][0]['status'], 'changed')


if __name__ == '__main__':
    unittest.main()
