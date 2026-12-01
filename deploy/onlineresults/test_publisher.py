"""Synthetic Linux filesystem checks; no production paths or event content."""
import copy
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import publisher as p


class PublisherTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / 'html'
        self.root.mkdir()

    def event(self, name, content=b'results'):
        path = self.root / name
        path.mkdir(parents=True)
        (path / 'index.htm').write_bytes(content)
        (path / 'nested').mkdir()
        (path / 'nested' / 'scores.json').write_bytes(b'{}')
        return path

    def new_event(self, slug='2026-12-01_live', season='2026-2027', month='12-Декабрь'):
        p.prepare_season(self.root, season)
        target = self.root / '.events' / season / month / slug
        target.mkdir()
        return target

    def test_calendar_and_multiday(self):
        self.assertEqual(p.event_date('2026-11-1415_event'), date(2026, 11, 14))
        self.assertEqual(p.season_for(date(2026, 6, 30)), '2025-2026')
        self.assertEqual(p.season_for(date(2026, 7, 1)), '2026-2027')
        for slug in ('2026-02-30_bad', '2026-11-1514_bad', 'unknown'):
            with self.assertRaises(ValueError):
                p.event_date(slug)

    def test_migrate_bytes_aliases_and_idempotency(self):
        self.event('2026-11-14_alpha', b'alpha')
        self.event('2025-2026/2026-10-24_oldseason', b'beta')
        assets = self.root / 'fonts'
        assets.mkdir()
        (assets / 'font.woff').write_bytes(b'font')
        (self.root / 'index.php').write_bytes(b'php')
        plan = p.make_plan(self.root)
        p.apply(self.root, plan)
        p.apply(self.root, plan)
        p.verify(self.root, plan)
        for alias in ('2026-11-14_alpha', '2026-2027/2026-11-14_alpha'):
            self.assertEqual((self.root / alias / 'index.htm').read_bytes(), b'alpha')
            self.assertFalse(os.path.isabs(os.readlink(self.root / alias)))
        for alias in ('2025-2026/2026-10-24_oldseason', '2026-10-24_oldseason',
                      '2026-2027/2026-10-24_oldseason'):
            self.assertEqual((self.root / alias / 'index.htm').read_bytes(), b'beta')
        self.assertEqual((assets / 'font.woff').read_bytes(), b'font')
        self.assertEqual((self.root / 'index.php').read_bytes(), b'php')
        self.assertEqual(stat_mode(self.root / '.events'), 0o2755)
        self.assertEqual(stat_mode(self.root / '.events/2026-2027'), 0o2755)
        for month in p.MONTH_DIRS:
            self.assertEqual(stat_mode(self.root / '.events/2026-2027' / month), 0o2775)

    def test_external_overrides_and_catalog_hidden_original_alias(self):
        self.event('2026-24-10_typo')
        self.event('test')
        self.event('country/legacy_event')
        plan = p.make_plan(self.root, {
            '2026-24-10_typo': '2026-10-24',
            'test': {'date': '2026-11-02', 'canonical': False},
            'country/legacy_event': {'date': '2026-05-30', 'canonical': False},
        })
        p.apply(self.root, plan)
        p.publish(self.root, plan)
        self.assertTrue((self.root / 'test').is_symlink())
        self.assertTrue((self.root / 'country/legacy_event').is_symlink())
        self.assertFalse((self.root / '2026-2027/test').exists())
        self.assertFalse((self.root / 'legacy_event').exists())
        self.assertFalse((self.root / '2025-2026/legacy_event').exists())

    def test_duplicate_slug_fails_before_moving(self):
        self.event('2026-11-14_same')
        self.event('2026-2027/2026-11-14_same')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            p.make_plan(self.root)
        self.assertFalse((self.root / '.events').exists())

    def test_public_file_collision_preserved(self):
        self.event('2026-2027/2026-11-14_event')
        (self.root / '2026-11-14_event').write_bytes(b'do not replace')
        with self.assertRaisesRegex(ValueError, 'collision'):
            p.make_plan(self.root)
        self.assertEqual((self.root / '2026-11-14_event').read_bytes(), b'do not replace')

    def test_source_change_after_planning_fails_before_move(self):
        event = self.event('2026-11-14_event')
        plan = p.make_plan(self.root)
        (event / 'index.htm').write_bytes(b'new live results')
        with self.assertRaisesRegex(ValueError, 'changed'):
            p.apply(self.root, plan)
        self.assertFalse((self.root / '.events').exists())

    def test_preexisting_storage_collision_never_overwritten(self):
        self.event('2026-12-01_live')
        plan = p.make_plan(self.root)
        target = self.new_event()
        (target / 'keep').write_bytes(b'keep')
        with self.assertRaises(ValueError):
            p.apply(self.root, plan)
        self.assertEqual((target / 'keep').read_bytes(), b'keep')

    def test_interrupted_move_resume(self):
        self.event('2026-11-14_event')
        plan = p.make_plan(self.root)
        entry = plan['entries'][0]
        p.prepare_season(self.root, entry['season'])
        p.rename_no_replace(self.root / entry['source'], p.target_for(self.root, entry))
        p.apply(self.root, plan)
        p.verify(self.root, plan)

    def test_atomic_move_does_not_replace_empty_directory(self):
        source = self.root / 'source'
        target = self.root / 'target'
        source.mkdir()
        target.mkdir()
        with self.assertRaises(FileExistsError):
            p.rename_no_replace(source, target)
        self.assertTrue(source.is_dir())

    def test_invalid_plan_paths_or_schema_fail(self):
        self.event('2026-11-14_event')
        original = p.make_plan(self.root)
        for key, value in (('source', '../escape'), ('slug', '../escape'),
                           ('month', '10-Октябрь'), ('season', '2025-2026')):
            plan = copy.deepcopy(original)
            plan['entries'][0][key] = value
            with self.assertRaises(ValueError):
                p.apply(self.root, plan)
        for path in ('/absolute', 'x/../escape', 'x//y', 'x\\y', './x', 'x\n'):
            with self.assertRaises(ValueError):
                p.relative(path)

    def test_untrusted_event_symlinks_rejected(self):
        event = self.event('2026-11-14_event')
        (event / 'escape').symlink_to('/tmp', target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'Symlinks'):
            p.make_plan(self.root)

    def test_storage_symlink_escape_rejected(self):
        (self.root / '.events').symlink_to('/tmp', target_is_directory=True)
        with self.assertRaises(ValueError):
            p.publish(self.root)

    def test_publish_empty_and_future_results_without_month_url(self):
        target = self.new_event()
        self.assertEqual(p.publish(self.root), 1)
        self.assertTrue((self.root / '2026-12-01_live').is_symlink())
        self.assertTrue((self.root / '2026-2027/2026-12-01_live').is_symlink())
        (target / 'index.htm').write_bytes(b'uploaded later')
        self.assertEqual(p.publish(self.root), 1)
        self.assertEqual((self.root / '2026-12-01_live/index.htm').read_bytes(), b'uploaded later')

    def test_runtime_collision_preflight_prevents_other_publications(self):
        self.new_event('2026-12-01_first')
        self.new_event('2026-12-02_second')
        (self.root / '2026-12-02_second').write_bytes(b'keep')
        with self.assertRaises(ValueError):
            p.publish(self.root)
        self.assertFalse((self.root / '2026-12-01_first').exists())

    def test_runtime_wrong_month_and_uploaded_symlink_fail(self):
        target = self.new_event(month='11-Ноябрь')
        with self.assertRaises(ValueError):
            p.publish(self.root)
        target.rmdir()
        target = self.new_event()
        (target / 'escape').symlink_to('/tmp', target_is_directory=True)
        with self.assertRaises(ValueError):
            p.publish(self.root)

    def test_unmanaged_public_symlink_is_not_replaced(self):
        self.new_event()
        (self.root / '2026-12-01_live').symlink_to('/tmp', target_is_directory=True)
        with self.assertRaises(ValueError):
            p.publish(self.root)
        self.assertEqual(os.readlink(self.root / '2026-12-01_live'), '/tmp')

    def test_dry_run_no_alias_or_lock_mutations(self):
        self.new_event()
        self.assertEqual(p.publish(self.root, dry_run=True), 1)
        self.assertFalse((self.root / '2026-12-01_live').exists())
        self.event('2026-11-14_event')
        plan = p.make_plan(self.root)
        plan_path = Path(self.temporary.name) / 'plan.json'
        plan_path.write_text(json.dumps(plan))
        lock_path = Path(self.temporary.name) / 'not-created.lock'
        import grp
        group = grp.getgrgid(os.getgid()).gr_name
        result = subprocess.run([sys.executable, p.__file__, 'apply', '--dry-run',
                                 '--root', str(self.root), '--plan', str(plan_path),
                                 '--lock', str(lock_path), '--group', group], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(lock_path.exists())
        self.assertTrue((self.root / '2026-11-14_event').is_dir())


def stat_mode(path):
    return path.stat().st_mode & 0o7777


if __name__ == '__main__':
    unittest.main()
