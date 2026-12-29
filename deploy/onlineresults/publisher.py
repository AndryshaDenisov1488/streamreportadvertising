#!/usr/bin/env python3
"""Migration 001 and fail-closed public aliases for private SFTP event storage."""
import argparse
import contextlib
import ctypes
from datetime import date
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import time
import tempfile

VERSION = 1
MONTHS = ('Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
          'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь')
MONTH_DIRS = tuple(f'{i:02}-{name}' for i, name in enumerate(MONTHS, 1))
SEASON = re.compile(r'^(\d{4})-(\d{4})$')
DATED = re.compile(r'^(\d{4})-(\d{2})-(\d{2})(\d{2})?(?:_|$)')


def fail(message):
    raise ValueError(message)


def relative(value):
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(p in ('.', '..') for p in path.parts):
        fail(f'Unsafe relative path: {value!r}')
    if str(path) != value or '\\' in value or any(ord(c) < 32 for c in value):
        fail(f'Noncanonical path: {value!r}')
    return path


def season_for(day):
    year = day.year if day.month >= 7 else day.year - 1
    return f'{year}-{year + 1}'


def valid_season(name):
    match = SEASON.fullmatch(name)
    return bool(match and int(match[2]) == int(match[1]) + 1)


def event_date(slug, override=None):
    if override is not None:
        return date.fromisoformat(override)
    match = DATED.match(slug)
    if not match:
        fail(f'Event name needs an explicit date override: {slug}')
    year, month, day = map(int, match.group(1, 2, 3))
    result = date(year, month, day)
    if match[4]:
        end = date(year, month, int(match[4]))
        if end < result:
            fail(f'Invalid multi-day date: {slug}')
    return result


def real_directory(path):
    if not path.is_dir() or path.is_symlink():
        fail(f'Expected a real directory: {path}')


def root_path(value):
    root = Path(value).absolute()
    if root == Path('/'):
        fail('Filesystem root cannot be an event web root')
    real_directory(root)
    if root.resolve() != root:
        fail('Web root and its ancestors must not be symlinks')
    return root


def fingerprint(path):
    real_directory(path)
    files, directories = {}, []
    for parent, dirs, names in os.walk(path, followlinks=False):
        for name in sorted(dirs + names):
            item = Path(parent) / name
            info = item.lstat()
            rel = item.relative_to(path).as_posix()
            if stat.S_ISDIR(info.st_mode):
                directories.append(rel)
            elif stat.S_ISREG(info.st_mode):
                with item.open('rb') as handle:
                    digest = hashlib.file_digest(handle, 'sha256').hexdigest()
                files[rel] = [info.st_size, digest]
            else:
                fail(f'Symlinks and special files are not allowed in events: {item}')
    payload = json.dumps({'directories': sorted(directories), 'files': files},
                         sort_keys=True, ensure_ascii=True).encode()
    return {'sha256': hashlib.sha256(payload).hexdigest(),
            'files': len(files), 'bytes': sum(info[0] for info in files.values())}


def reject_links(path):
    """Validate all files, reporting incomplete transfers without reading content."""
    def unreadable(error):
        raise error
    uploading = False
    for parent, dirs, names in os.walk(path, followlinks=False, onerror=unreadable):
        for name in dirs + names:
            item = Path(parent) / name
            try:
                info = item.lstat()
            except FileNotFoundError:
                # SFTP may atomically rename a temporary upload after os.walk lists it.
                if name.endswith(('.tmp', '.filepart')) and name in names:
                    continue
                raise
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                fail(f'Symlinks and special files are not allowed in events: {item}')
            if stat.S_ISREG(info.st_mode) and name.endswith(('.tmp', '.filepart')):
                uploading = True
    return uploading


def _legacy_sources(root, overrides):
    sources = []
    for item in sorted(root.iterdir()):
        if item.name.startswith('.') or not item.is_dir() or item.is_symlink():
            continue
        if valid_season(item.name):
            sources.extend(child for child in sorted(item.iterdir())
                           if child.is_dir() and not child.is_symlink())
        elif re.match(r'^\d{4}-', item.name) or item.name in overrides:
            sources.append(item)
    # Explicit nested overrides cover legacy non-season containers.
    for name in overrides:
        parts = relative(name)
        if len(parts.parts) > 2:
            fail('Legacy sources may be at most two levels deep')
        source = root / name
        real_directory(source)
        assert_parents(root, source)
        if source not in sources:
            sources.append(source)
    return sources


def make_plan(root, overrides=None, exclude_sources=None):
    """Plan only dated root folders and season children; leave assets untouched."""
    overrides = overrides or {}
    excluded = set(exclude_sources or [])
    if len(excluded) != len(exclude_sources or []):
        fail('Duplicate excluded source')
    sources = _legacy_sources(root, overrides)
    entries = []
    passthrough = []
    used_overrides = set()
    for source in sources:
        name = source.relative_to(root).as_posix()
        if name in excluded:
            day = event_date(source.name)
            passthrough.append({'source': name, 'date': day.isoformat(),
                                'season': season_for(day), 'slug': source.name})
            continue  # Do not hash, traverse, move, chmod or publish the live source.
        settings = overrides.get(name)
        override = settings.get('date') if isinstance(settings, dict) else settings
        canonical = settings.get('canonical', True) if isinstance(settings, dict) else True
        if settings is not None:
            used_overrides.add(name)
        day = event_date(source.name, override)
        season = season_for(day)
        entries.append({'source': name, 'date': day.isoformat(), 'slug': source.name,
                        'season': season, 'month': MONTH_DIRS[day.month - 1],
                        'canonical': canonical,
                        'aliases': sorted({name, source.name, f'{season}/{source.name}'} if canonical else {name}),
                        'manifest': fingerprint(source)})
    if set(overrides) != used_overrides:
        fail(f'Unused date overrides: {sorted(set(overrides) - used_overrides)}')
    if {entry['source'] for entry in passthrough} != excluded:
        fail('Excluded source is absent or not a real event directory')
    plan = {'version': VERSION, 'root': str(root), 'entries': entries,
            'passthrough': passthrough}
    validate_plan(root, plan)
    preflight(root, plan)
    return plan


def _validated_aliases(entry):
    source = relative(entry['source'])
    slug = entry['slug']
    if len(relative(slug).parts) != 1 or slug.startswith('.'):
        fail('Invalid event slug')
    if len(source.parts) not in (1, 2) or source.name != slug:
        fail('Invalid original source')
    if any(part.startswith('.') for part in source.parts):
        fail('Hidden directories cannot be migration sources')
    day = date.fromisoformat(entry['date'])
    if entry['season'] != season_for(day) or entry['month'] != MONTH_DIRS[day.month - 1]:
        fail('Event date does not match storage season/month')
    canonical = entry.get('canonical', True)
    if not isinstance(canonical, bool):
        fail('canonical must be boolean')
    expected = {str(source), slug, f"{entry['season']}/{slug}"} if canonical else {str(source)}
    if set(entry['aliases']) != expected:
        fail('Unexpected aliases in migration plan')
    return (source, slug, expected)


def _validate_passthrough(entries, seen_sources, seen_slugs, seen_aliases):
    for entry in entries:
        source = relative(entry['source'])
        day = event_date(entry['slug'])
        if (len(source.parts) != 2 or source.name != entry['slug']
                or source.parts[0] != season_for(day)
                or entry['season'] != season_for(day) or entry['date'] != day.isoformat()):
            fail('Passthrough must be an original season/dated-event directory')
        if source.as_posix() in seen_sources or entry['slug'] in seen_slugs:
            fail('Passthrough source/slug overlaps another event')
        if any(source.as_posix() == alias or source.as_posix().startswith(alias + '/')
               or alias.startswith(source.as_posix() + '/') for alias in seen_aliases):
            fail('Passthrough overlaps an alias')
        if any(source.as_posix().startswith(other + '/') or other.startswith(source.as_posix() + '/')
               for other in seen_sources):
            fail('Passthrough overlaps another source')
        seen_sources.add(source.as_posix())
        seen_slugs.add(entry['slug'])
        seen_aliases.add(source.as_posix())


def validate_plan(root, plan):
    if plan.get('version') != VERSION or plan.get('root') != str(root):
        fail('Plan version/root mismatch')
    seen_sources, seen_slugs, seen_aliases = set(), set(), set()
    for entry in plan['entries']:
        source, slug, expected = _validated_aliases(entry)
        if str(source) in seen_sources or slug in seen_slugs or seen_aliases & expected:
            fail(f'Duplicate source, slug or alias: {slug}')
        seen_sources.add(str(source))
        seen_slugs.add(slug)
        seen_aliases.update(expected)
    for source in seen_sources:
        if any(str(parent) in seen_sources for parent in relative(source).parents if str(parent) != '.'):
            fail('Overlapping source directories')
    _validate_passthrough(plan.get('passthrough', []), seen_sources, seen_slugs, seen_aliases)
    # A top-level alias must never double as a parent season directory.
    for entry in plan['entries']:
        if valid_season(entry['slug']):
            fail('Event slug conflicts with season namespace')


def target_for(root, entry):
    return root / '.events' / entry['season'] / entry['month'] / entry['slug']


def assert_parents(root, path):
    for parent in path.relative_to(root).parents:
        actual = root / parent
        if actual.exists() or actual.is_symlink():
            real_directory(actual)


def managed_link(alias, target):
    return alias.is_symlink() and os.readlink(alias) == os.path.relpath(target, alias.parent)


def check_passthrough(root, plan, require_placeholder=False):
    """Only stat the original live directory; never descend into its contents."""
    for entry in plan.get('passthrough', []):
        source = root / entry['source']
        assert_parents(root, source)
        real_directory(source)
        placeholder = root / '.events' / entry['season'] / entry['slug']
        assert_parents(root, placeholder)
        if placeholder.exists() or placeholder.is_symlink():
            real_directory(placeholder)
            if placeholder.stat().st_uid != 0:
                fail(f'Passthrough placeholder must be root-owned: {placeholder}')
            if placeholder.stat().st_mode & 0o022:
                fail(f'Passthrough placeholder must not be writable by SFTP users: {placeholder}')
            if next(placeholder.iterdir(), None) is not None:
                fail(f'Passthrough placeholder must be empty: {placeholder}')
        elif require_placeholder:
            fail(f'Missing passthrough placeholder: {placeholder}')


def preflight(root, plan):
    """Check every entry before making any change; support interrupted applies."""
    validate_plan(root, plan)
    check_passthrough(root, plan)
    for entry in plan['entries']:
        source, target = root / entry['source'], target_for(root, entry)
        assert_parents(root, target)
        target_exists = target.exists() or target.is_symlink()
        if target_exists:
            real_directory(target)
            if fingerprint(target) != entry['manifest']:
                fail(f'Storage differs from migration manifest: {target}')
            if source.exists() and not managed_link(source, target):
                fail(f'Both original source and storage exist: {source}')
        else:
            if fingerprint(source) != entry['manifest']:
                fail(f'Source changed since planning: {source}')
        for value in entry['aliases']:
            alias = root / value
            assert_parents(root, alias)
            if alias == source and not target_exists:
                continue
            if (alias.exists() or alias.is_symlink()) and not managed_link(alias, target):
                fail(f'Public alias collision: {alias}')


def directory(path, mode, gid=None):
    if not path.exists():
        path.mkdir(mode=mode)
    real_directory(path)
    if gid is not None:
        os.chown(path, 0, gid)
    path.chmod(mode)


def prepare_season(root, season, gid=None):
    directory(root / '.events', 0o2755, gid)
    directory(root / '.events' / season, 0o2755, gid)
    for month in MONTH_DIRS:
        directory(root / '.events' / season / month, 0o2775, gid)


def rename_no_replace(source, target):
    # Linux renameat2 provides atomic NOREPLACE even against concurrent SFTP mkdir.
    libc = ctypes.CDLL(None, use_errno=True)
    function = getattr(libc, 'renameat2', None)
    if function is None:
        fail('Linux renameat2 is required; no overwrite-capable fallback')
    if function(-100, os.fsencode(source), -100, os.fsencode(target), 1) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def publish_alias(root, value, target):
    alias = root / relative(value)
    assert_parents(root, alias)
    if managed_link(alias, target):
        return
    if alias.exists() or alias.is_symlink():
        fail(f'Public alias collision: {alias}')
    if alias.parent != root:
        # Existing public season/container may still have active SFTP writers.
        # Never change its mode, owner or setgid bit during alias publication.
        if not alias.parent.exists():
            alias.parent.mkdir(mode=0o755)
        real_directory(alias.parent)
    # symlink fails with EEXIST on a concurrent writer; it never replaces files.
    alias.symlink_to(os.path.relpath(target, alias.parent), target_is_directory=True)


def apply(root, plan, gid=None):
    preflight(root, plan)
    for entry in plan.get('passthrough', []):
        prepare_season(root, entry['season'], gid)
        directory(root / '.events' / entry['season'] / entry['slug'], 0o555, gid)
    for entry in plan['entries']:
        prepare_season(root, entry['season'], gid)
        source, target = root / entry['source'], target_for(root, entry)
        if not target.exists():
            rename_no_replace(source, target)
        for value in entry['aliases']:
            publish_alias(root, value, target)
    verify(root, plan)


def verify(root, plan):
    validate_plan(root, plan)
    check_passthrough(root, plan, require_placeholder=True)
    for entry in plan['entries']:
        target = target_for(root, entry)
        assert_parents(root, target)
        if fingerprint(target) != entry['manifest']:
            fail(f'Migrated contents differ: {target}')
        for value in entry['aliases']:
            alias = root / value
            assert_parents(root, alias)
            if not managed_link(alias, target) or alias.resolve() != target.resolve():
                fail(f'Missing or incorrect public alias: {alias}')


def update_status(path, waiting, failed):
    """Expose one bounded, aggregate signal for monitoring, including across timer runs."""
    try:
        previous = json.loads(path.read_text(encoding="ascii"))
    except FileNotFoundError:
        previous = {}
    cycles = min(2, previous.get("cycles", 0) + 1) if waiting else 0
    alert = bool(failed or cycles >= 2)
    result = dict(utc=int(time.time()), waiting=waiting, failed=failed, cycles=cycles, alert=alert)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        json.dump(result, handle)
    os.replace(handle.name, path)
    if alert and (not previous.get("alert") or failed != previous.get("failed")):
        print(f"<3>Publication alert failed={failed} waiting={waiting}", file=sys.stderr)
    elif not alert and previous.get("alert"):
        print("<5>Publication alert cleared", file=sys.stderr)


def publish(root, plan=None, gid=None, dry_run=False, *, status_file=None):
    stats = {"waiting": 0}
    try:
        result = _publish(root, plan, gid, dry_run, stats)
    except (ValueError, OSError, KeyError):
        if status_file and not dry_run:
            update_status(status_file, stats["waiting"], True)
        raise
    if status_file and not dry_run:
        update_status(status_file, stats["waiting"], False)
    return result


def _publish_candidates(root, candidates, waiting, invalid):
    validated = len(candidates)
    for event, aliases, missing, original in candidates:
        if not missing:
            continue
        # SFTP can rename a folder or start an upload while siblings are scanned.
        try:
            real_directory(event)
            if not os.path.samestat(original, event.lstat()):
                fail('Event directory changed during validation')
            if reject_links(event):
                waiting.append(event.name)
                validated -= 1
                continue
            modified = event.stat().st_mtime
        except (ValueError, OSError) as exc:
            invalid.append(f'{str(event)!r}: {str(exc)!r}')
            continue
        try:
            for value in aliases:
                publish_alias(root, value, event)
        except FileExistsError:
            raise  # Collision after preflight: stop without replacing the new file.
        except OSError as exc:
            invalid.append(f'{str(event)!r}: {str(exc)!r}')
            continue
        print(f'Published {event.name!r} directory_age_s={max(0, time.time() - modified):.1f}')
    return validated


def _aliases_missing(root, aliases, event):
    missing = False
    for value in aliases:
        alias = root / relative(value)
        assert_parents(root, alias)
        if (alias.exists() or alias.is_symlink()) and not managed_link(alias, event):
            fail(f'Public alias collision: {alias}')
        if not alias.is_symlink():
            missing = True
    return missing


def _storage_candidates(root, plan, overrides, legacy, waiting, invalid):
    storage = root / '.events'
    real_directory(storage)
    passthrough = {(entry['season'], entry['slug']) for entry in (plan or {}).get('passthrough', [])}
    candidates, slugs = [], {slug for _, slug in passthrough}
    for season in sorted(storage.iterdir()):
        real_directory(season)
        if not valid_season(season.name):
            fail(f'Invalid storage season: {season}')
        for month in sorted(season.iterdir()):
            real_directory(month)
            if (season.name, month.name) in passthrough:
                continue  # Empty host placeholder; SFTP view gets a separate child bind.
            if month.name not in MONTH_DIRS:
                fail(f'Invalid month folder: {month}')
            for event in sorted(month.iterdir()):
                if event.name in slugs:
                    fail(f'Duplicate storage event slug: {event.name}')
                slugs.add(event.name)
                key = (season.name, month.name, event.name)
                try:
                    real_directory(event)
                    original = event.lstat()
                    relative(event.name)
                    if event.name.startswith('.'):
                        fail('Invalid event slug')
                    day = event_date(event.name, overrides.get(key))
                    if season.name != season_for(day) or month.name != MONTH_DIRS[day.month - 1]:
                        fail('Event date does not match destination')
                    uploading = reject_links(event)
                except (ValueError, OSError) as exc:
                    invalid.append(f'{str(event)!r}: {str(exc)!r}')
                    continue
                # Alias collisions still abort the entire preflight before any write.
                aliases = legacy.get(key, [event.name, f'{season.name}/{event.name}'])
                missing = _aliases_missing(root, aliases, event)
                if missing and uploading:
                    waiting.append(event.name)
                    continue
                candidates.append((event, aliases, missing, original))
    return candidates


def _publish(root, plan, gid, dry_run, stats):
    """Publish new folders, including empty uploads; never move/remove old data."""
    overrides = {}
    legacy = {}
    if plan:
        validate_plan(root, plan)
        check_passthrough(root, plan, require_placeholder=True)
        for entry in plan['entries']:
            overrides[(entry['season'], entry['month'], entry['slug'])] = entry['date']
            legacy[(entry['season'], entry['month'], entry['slug'])] = entry['aliases']
    waiting, invalid = [], []
    candidates = _storage_candidates(root, plan, overrides, legacy, waiting, invalid)
    validated = len(candidates)
    if not dry_run:
        validated = _publish_candidates(root, candidates, waiting, invalid)
    stats["waiting"] = len(waiting)
    for slug in waiting:
        print(f'Waiting for unfinished upload event={slug!r}', file=sys.stderr)
    if waiting:
        print(f'Waiting for unfinished uploads: {len(waiting)}', file=sys.stderr)
    if invalid:
        fail(f'Invalid event folders: {len(invalid)}. ' + ' | '.join(invalid[:5]))
    return validated


@contextlib.contextmanager
def locked(path):
    import fcntl
    with open(path, 'a', encoding='utf-8') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('plan', 'apply', 'verify', 'publish', 'prepare-season'))
    parser.add_argument('--root', default='/var/www/html')
    parser.add_argument('--plan', help='Protected external migration plan JSON')
    parser.add_argument('--overrides', help='JSON map of original paths to ISO dates')
    parser.add_argument('--exclude-source', action='append', default=[],
                        help='Keep this original season/event live; repeatable, no content traversal')
    parser.add_argument('--lock', default='/run/lock/onlineresults-publisher.lock')
    parser.add_argument('--group', default='www-data')
    parser.add_argument('--status-file', type=Path, help='Private publisher health file outside event storage')
    parser.add_argument('--season', help='July–June season for prepare-season, e.g. 2027-2028')
    parser.add_argument('--dry-run', action='store_true', help='Validate without filesystem mutations')
    args = parser.parse_args()
    if args.exclude_source and args.command != 'plan':
        parser.error('--exclude-source is only valid when generating a new plan')
    root = root_path(args.root)
    import grp
    gid = grp.getgrnam(args.group).gr_gid
    # Planning and dry-run must not even create a lock file.
    guard = contextlib.nullcontext() if args.command == 'plan' or args.dry_run else locked(args.lock)
    with guard:
        if args.command == 'prepare-season':
            if not args.season or not valid_season(args.season):
                parser.error('A valid --season is required')
            storage = root / '.events' / args.season
            assert_parents(root, storage)
            if storage.exists() or storage.is_symlink():
                real_directory(storage)
            if not args.dry_run:
                prepare_season(root, args.season, gid)
            return
        if args.command == 'plan':
            overrides = json.loads(Path(args.overrides).read_text()) if args.overrides else {}
            print(json.dumps(make_plan(root, overrides, args.exclude_source), ensure_ascii=False, indent=2))
            return
        plan = json.loads(Path(args.plan).read_text()) if args.plan else None
        if args.command in ('apply', 'verify') and plan is None:
            parser.error('--plan is required')
        if args.command == 'apply':
            if args.dry_run:
                preflight(root, plan)
            else:
                apply(root, plan, gid)
        elif args.command == 'verify':
            verify(root, plan)
        else:
            print(f'Validated {publish(root, plan, gid, args.dry_run, status_file=args.status_file)} events')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyError) as exc:
        print(f'Publisher failed: {exc}', file=sys.stderr)
        sys.exit(1)
