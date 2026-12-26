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
from unittest.mock import patch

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

    def test_only_disappearing_temporary_uploads_are_tolerated(self):
        for dirs, names, error in (
            ([], ['live-index.json.tmp'], None),
            ([], ['upload.filepart'], None),
            ([], ['scores.json'], FileNotFoundError),
            (['folder.tmp'], [], FileNotFoundError),
        ):
            with self.subTest(dirs=dirs, names=names), patch.object(
                p.os, 'walk', return_value=[(self.root, dirs, names)]
            ):
                if error:
                    with self.assertRaises(error):
                        p.reject_links(self.root)
                else:
                    p.reject_links(self.root)

    def test_temporary_upload_symlink_is_still_rejected(self):
        (self.root / 'index.htm.tmp').symlink_to('missing')
        with self.assertRaisesRegex(ValueError, 'Symlinks'):
            p.reject_links(self.root)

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

    def test_bad_event_does_not_block_independent_valid_upload(self):
        self.new_event('bad')
        good = self.new_event('2026-12-01_good')
        with patch.object(p, 'publish_alias') as publish:
            with self.assertRaisesRegex(ValueError, 'Invalid event folders: 1'):
                p.publish(self.root)
            self.assertEqual([x.args[2] for x in publish.call_args_list], [good, good])

    def test_folder_disappears_between_validation_and_publication(self):
        gone = self.new_event('2026-12-01_first')
        good = self.new_event('2026-12-02_second')
        check = p.reject_links
        visits = []

        def race(path):
            uploading = check(path)
            visits.append(path)
            if path == gone and visits.count(path) == 2:
                gone.rmdir()
            return uploading

        with patch.object(p, 'reject_links', side_effect=race), patch.object(p, 'publish_alias') as publish:
            with self.assertRaisesRegex(ValueError, 'Invalid event folders: 1'):
                p.publish(self.root)
            self.assertEqual([x.args[2] for x in publish.call_args_list], [good, good])

    def test_upload_started_during_preflight_is_deferred_and_logged_each_cycle(self):
        target = self.new_event()
        check = p.reject_links
        pending = target / 'archive.filepart'

        def race(path):
            uploading = check(path)
            pending.touch()
            return uploading

        with patch.object(p, 'reject_links', side_effect=race), patch.object(p, 'publish_alias') as publish, \
                patch('sys.stderr') as journal:
            for _ in range(2):
                self.assertEqual(p.publish(self.root), 0)
            publish.assert_not_called()
            self.assertEqual(sum(target.name in call.args[0] for call in journal.write.call_args_list), 2)

    def test_persistent_wait_and_collision_raise_anonymous_alert(self):
        target = self.new_event()
        marker = target / "results.tmp"
        marker.touch()
        state = self.root.parent / "status.json"
        with patch("sys.stderr") as journal:
            p.publish(self.root, status_file=state, dry_run=True)
            self.assertFalse(state.exists())
            p.publish(self.root, status_file=state)
            self.assertFalse(json.loads(state.read_text())["alert"])
            for _ in range(2):
                p.publish(self.root, status_file=state)
            self.assertTrue(json.loads(state.read_text())["alert"])
            self.assertNotIn(target.name, state.read_text())
            self.assertEqual(sum("<3>Publication" in c.args[0] for c in journal.write.call_args_list), 1)
            marker.rename(target / "results.htm")
            for _ in range(2):
                self.assertEqual(p.publish(self.root, status_file=state), 1)
            self.assertFalse(json.loads(state.read_text())["alert"])
            alias = self.root / target.name
            alias.unlink()
            alias.mkdir()
            with self.assertRaisesRegex(ValueError, "collision"):
                p.publish(self.root, status_file=state)
            self.assertTrue(json.loads(state.read_text())["failed"])
            self.assertFalse(alias.is_symlink())

    def test_pending_upload_waits_until_rename_and_still_checks_collisions(self):
        target = self.new_event()
        pending = target / 'results.htm.tmp'
        pending.write_bytes(b'partial')
        with patch.object(p, 'publish_alias') as publish:
            self.assertEqual(p.publish(self.root), 0)
            publish.assert_not_called()
            pending.rename(target / 'results.htm')
            self.assertEqual(p.publish(self.root), 1)
            self.assertEqual(publish.call_count, 2)
            (target / 'more.filepart').write_bytes(b'partial')
            (self.root / target.name).write_bytes(b'keep')
            with self.assertRaisesRegex(ValueError, 'collision'):
                p.publish(self.root)

    def test_dry_run_with_bad_event_does_not_mutate_valid_sibling(self):
        self.new_event('2026-02-31_invalid')
        self.new_event()
        with patch.object(p, 'publish_alias') as publish:
            with self.assertRaisesRegex(ValueError, 'Invalid event folders'):
                p.publish(self.root, dry_run=True)
            publish.assert_not_called()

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

    def test_passthrough_is_never_hashed_moved_or_modified(self):
        past = self.event('2026-2027/2026-11-14_past')
        live = self.event('2026-2027/2026-12-01_live')
        season = live.parent
        season.chmod(0o2775)
        original_live = live.stat()
        original_parent = season.stat()
        original_fingerprint = p.fingerprint
        def guarded(path):
            if path == live or live in path.parents:
                self.fail('Excluded live event was hashed')
            return original_fingerprint(path)
        with patch.object(p, 'fingerprint', side_effect=guarded):
            plan = p.make_plan(self.root, exclude_sources=['2026-2027/2026-12-01_live'])
            self.assertEqual(len(plan['entries']), 1)
            self.assertNotIn('manifest', plan['passthrough'][0])
            p.apply(self.root, plan)
            (live / 'live.json').write_bytes(b'current updates continue')
            with patch.object(p, 'reject_links', wraps=p.reject_links) as scanned:
                p.publish(self.root, plan)
                self.assertNotIn(live, [call.args[0] for call in scanned.call_args_list])
            p.verify(self.root, plan)
        self.assertEqual(live.stat().st_ino, original_live.st_ino)
        self.assertEqual(live.stat().st_dev, original_live.st_dev)
        self.assertEqual(live.stat().st_mode, original_live.st_mode)
        self.assertEqual(live.stat().st_uid, original_live.st_uid)
        self.assertEqual(season.stat().st_mode, original_parent.st_mode)
        self.assertEqual(season.stat().st_uid, original_parent.st_uid)
        self.assertFalse(live.is_symlink())
        self.assertFalse((self.root / '2026-12-01_live').exists())
        placeholder = self.root / '.events/2026-2027/2026-12-01_live'
        self.assertTrue(placeholder.is_dir())
        self.assertEqual(list(placeholder.iterdir()), [])
        self.assertEqual(stat_mode(placeholder), 0o555)
        self.new_event('2026-12-02_next')
        self.assertEqual(p.publish(self.root, plan), 2)
        self.assertTrue((self.root / '2026-12-02_next').is_symlink())

    def test_passthrough_populated_or_symlink_placeholder_fails(self):
        self.event('2026-2027/2026-12-01_live')
        plan = p.make_plan(self.root, exclude_sources=['2026-2027/2026-12-01_live'])
        p.apply(self.root, plan)
        placeholder = self.root / '.events/2026-2027/2026-12-01_live'
        (placeholder / 'unexpected').write_bytes(b'keep')
        with self.assertRaisesRegex(ValueError, 'empty'):
            p.publish(self.root, plan)
        self.assertEqual((placeholder / 'unexpected').read_bytes(), b'keep')
        (placeholder / 'unexpected').unlink()
        placeholder.rmdir()
        placeholder.symlink_to(self.root / '2026-2027/2026-12-01_live', target_is_directory=True)
        with self.assertRaises(ValueError):
            p.apply(self.root, plan)

    def test_passthrough_rejects_source_alias_and_bad_exclusions(self):
        live = self.event('2026-2027/2026-12-01_live')
        for excluded in ('../escape', 'fonts', '2026-2027/missing', '2025-2026/2026-12-01_live'):
            with self.assertRaises(ValueError):
                p.make_plan(self.root, exclude_sources=[excluded])
        plan = p.make_plan(self.root, exclude_sources=['2026-2027/2026-12-01_live'])
        mutated = copy.deepcopy(plan)
        mutated['passthrough'].append(copy.deepcopy(mutated['passthrough'][0]))
        with self.assertRaises(ValueError):
            p.apply(self.root, mutated)
        live.rename(live.with_name('original'))
        live.symlink_to(live.with_name('original'), target_is_directory=True)
        with self.assertRaises(ValueError):
            p.preflight(self.root, plan)

    def test_reserved_passthrough_slug_cannot_publish_from_month(self):
        self.event('2026-2027/2026-12-01_live')
        plan = p.make_plan(self.root, exclude_sources=['2026-2027/2026-12-01_live'])
        p.apply(self.root, plan)
        self.new_event()
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            p.publish(self.root, plan)
        self.assertFalse((self.root / '2026-12-01_live').exists())

    def test_existing_alias_parent_attributes_preserved(self):
        self.new_event()
        parent = self.root / '2026-2027'
        parent.mkdir(mode=0o2775)
        parent.chmod(0o2775)
        before = parent.stat()
        p.publish(self.root)
        after = parent.stat()
        self.assertEqual((before.st_mode, before.st_uid, before.st_gid),
                         (after.st_mode, after.st_uid, after.st_gid))


def stat_mode(path):
    return path.stat().st_mode & 0o7777


if __name__ == '__main__':
    unittest.main()
