# Online results: migration 001 and SFTP publication

Shared Mainstream infrastructure on `31.128.41.221:2222`; independent of the
streaming application's Python environment. Uses Linux and Python 3.11+ stdlib.
No live event contents, inventories, date overrides or migration plans belong in
Git. Use root-only external operational files and independent verified backups.

## Storage and stable URLs

Real event directories live at
`/var/www/html/.events/<July–June season>/<month>/<original slug>`.
Month names are `01-Январь`, `02-Февраль`, `03-Март`, `04-Апрель`, `05-Май`,
`06-Июнь`, `07-Июль`, `08-Август`, `09-Сентябрь`, `10-Октябрь`, `11-Ноябрь`,
`12-Декабрь`. Dates from January–June belong to the season starting the previous
year. Multi-day names such as `2026-11-1415_event` use the first day.

Public relative symlinks expose both `/slug/` and `/season/slug/` without months.
An original wrong-season URL is retained as an additional alias. Existing root
assets, PHP, styles, fonts and loose results stay at their original public paths;
the SFTP view excludes them. The existing PHP catalog traverses season aliases;
its root-symlink skip and legacy redirect maps must remain intact. Nginx must
deny direct dot-path requests such as `/.events/...`; test this explicitly.

The SFTP chroot stays `/srv/sftp`, initial directory `/html`, but its bind mount
must point to `/var/www/html/.events`. Keep storage and season directories owned
by root:`www-data`, mode `2755`, all twelve month directories mode `2775`.
Accounts `main` and `nastya` need `www-data` membership and upload umask `0002`.
Disable SFTP `symlink` and `hardlink` requests for these accounts with the
supported `internal-sftp -P symlink,hardlink` option; verify ordinary upload,
rename and unlink still work. A periodic scanner cannot prevent a malicious
symlink being followed by HTTP between scans, so this is a required access gate.
Verify existing event file ownership/ACLs allow both users to edit results;
publisher preserves event contents and does not recursively change file modes.
Users may create event folders inside months, but cannot create season/month
folders or upload root assets through SFTP. Prepare a future season explicitly
with `publisher.py prepare-season --season 2027-2028`.

## Plan, backup, apply and verify

1. Coordinate a quiet window for the events being moved. Their calculator/SFTP
   writers must be paused before the final backup/plan and through cutover. The
   live passthrough procedure below can explicitly exclude an active event from
   all content traversal/moves. A publisher lock cannot freeze external writers.
   Without a tested passthrough mount, do not cut over live
   competition uploads or use a lazy unmount to leave old sessions writing into
   the previous mount. No migration starts without a fresh verified independent
   backup of all public contents, metadata/ACLs, nginx/SSH/fstab and catalog files,
   and a checked restore path. The shared `mainstream-backup` includes hidden
   `.events` inside `/var/www/html`; verify extracted sample aliases and content.
2. Resolve malformed/undated event names from the inventory and actual event
   contents using an external JSON map. Values are ISO dates or objects such as
   `{"date":"2026-05-30","canonical":false}`. `canonical:false` retains only
   the original URL, keeping previously catalog-hidden events from acquiring
   new root/season cards. Nested legacy sources up to two levels are supported.
   Do not guess historical dates or store production-specific overrides in Git.
3. Generate an immutable plan (umask `0077`) with
   `python3 publisher.py plan --overrides /protected/dates.json > /protected/plan001.json`.
   Planning is read-only and creates no lock or storage folders. The plan holds
   original paths/aliases, dates, target layout and compact per-event SHA256,
   file counts and byte counts. Retain the detailed original inventory with the
   backup. Inspect every source/alias, entry count and collision result.
4. Run `python3 publisher.py apply --plan /protected/plan001.json --dry-run`.
   After independent review and backup gates pass, run the same command without
   `--dry-run`, then `verify --plan /protected/plan001.json`. Apply checks all
   sources first, moves directories with atomic `RENAME_NOREPLACE`, and creates
   relative symlinks without replacing any existing path. Interrupted applies
   can resume only when stored contents still match the immutable manifest.
   Event names/aliases/targets cannot collide. Symlinks and special files inside
   event uploads are rejected. Failures leave data in place for investigation;
   there is no automatic deletion, overwrite or rollback.
5. Before reopening writers, switch and persist the SFTP bind mount, confirm SSH
   chroot/initial directory and root/month write permissions, install publication
   below, and test old URLs, a wrong-season alias, canonical monthless URLs and
   original hidden-catalog URLs. Compare original event hashes/counts, root
   assets, loose files, existing catalog and redirects. Verify direct storage
   requests return forbidden/not-found. Test a new empty synthetic event folder,
   alias creation within five seconds, and subsequently uploaded HTML/assets.
   Avoid publishing test competition content to an operator-facing catalog.

## Phase 1: retain an active event at its original path

Planning accepts repeatable `--exclude-source <season>/<dated-slug>` arguments.
Each excluded source must be an existing real directory in its date-derived
season. It is recorded under `passthrough` as source/date/season/slug, without a
content hash. Planning, migration, verification and publication never traverse,
move or chmod that source. Duplicate sources/slugs, overlaps with moved events
or public aliases, unsafe paths and symlink sources fail closed.

Apply creates a root-owned empty read-only `0555` placeholder at
`.events/<season>/<slug>`. This is the only permitted non-month entry at a storage
season root. Publisher validates and skips the known placeholder without reading
live contents. Unexpected, populated, writable or symlink placeholders fail.
It does not create a new alias for the excluded event; the old public physical
directory and its inode/permissions remain intact. Months and new events keep
their ordinary organized layout and automatic monthless aliases.

The operator must build a **private staged mount tree**: bind `.events` as the
view root, then bind the untouched original public event directory onto the
view's `<season>/<slug>` placeholder. A child bind belongs only to that SFTP view,
not to the host `.events` path (which must remain empty for verification).

**Mandatory propagation gate before any overlay:** run
`mount --make-rprivate /srv/sftp/html` on the existing SFTP home mount first.
It may inherit the root filesystem's shared peer group; overlaying such a mount
can propagate the new view back onto `/var/www/html` and hide the public PHP
controller. Also run `mount --make-rprivate <staged-view>` **after all child binds
are attached**, immediately before recursive-binding the staged view onto the
home mount: a child bind can inherit shared propagation from its source even
when its parent was already private. Inspect `findmnt -R` and propagation fields
for both trees, including every child. Require no shared/master peer dependency.
Persist **both** parent and live child bind entries with `bind,private` options
and correct parent-before-child ordering; validate resulting mount propagation
after boot, not merely the text in `/etc/fstab`.

After the isolated shared-peer regression test below, atomically recursive-bind
the complete staged view over `/srv/sftp/html`; do not expose an intermediate empty live path or
discard open descriptors with a lazy unmount. Existing live descriptors and new
absolute SFTP paths must all resolve to the original source device/inode.
Persist both parent and child binds with correct systemd/fstab ordering. Prove
live heartbeat continuity, contents and ownership/modes before and after the
switch. Resume/new connections must use the unchanged live relative path.

This procedure does not pause or move the excluded live source. It still
requires verified backups, stable non-excluded event contents, independent review
and actual SFTP/HTTP/mount checks. After the event finishes, plan its separate
reviewed migration; never remove a passthrough exception or mount while writers
still use it. Configuration plans and backup restore instructions must retain
the exception until that later migration completes.

### Isolated mount regression recipe

This is an operator-only privileged test in a disposable `unshare --mount`
namespace, never part of ordinary unit tests and never against production paths.
Use a fresh temporary tree with a self-bind-mounted `public` root containing a
`controller.php` sentinel, an `events` subtree and a real `season/live` source.
Mark that temporary public mount shared, then bind it onto temporary `home` so
the old home deliberately shares the public peer group. Confirm `findmnt` shows
the shared relationship; this reproduces the dangerous precondition.

Open descriptors to old home and live source, record source device/inode and
sentinel bytes. Make the old temporary home recursively private **before** its
overlay. Bind `public/events` onto temporary `stage`, attach the separate original
live source at `stage/season/live`, and make the complete stage recursively
private **after** attaching that child. Recursive-bind stage over temporary home.
Assert the public controller sentinel is still visible and byte-identical;
public/events' placeholder is still empty; old descriptors, original live source
and new absolute home live path share the same device/inode; writes through each
live path remain visible through the others. Check recursive propagation is
private on stage and home. Verify unmounting stage does not affect the new home
or public root. Exit the isolated namespace before removing its temporary tree.
Any failed assertion blocks the real cutover.

`verify` compares migration-time data, so it will intentionally fail after real
uploads modify events. Use it during the frozen cutover window. The runtime
publisher validates layout, dates, collisions and uploaded symlinks but does not
rehash every content file. It never removes aliases or event directories. If a
folder is renamed/deleted, old aliases remain; an operator must review affected
public URLs rather than silently deleting them. A malformed individual event
is skipped and the service exits unsuccessfully after publishing valid siblings.
Duplicate slugs, alias collisions, malformed season/month directories and
passthrough errors still stop the entire pass before publication.
Empty folders remain valid. A new alias waits while a regular file ending
in `.tmp` or `.filepart` is present. Existing aliases remain live. A writer
needing an atomic first publication must stage under such a temporary name
until all files are ready. The journal reports waiting counts, invalid events
and directory age on first publication (an estimate, not transfer duration).
Watch the service journal for `Waiting for unfinished upload event=` with the
same slug in two consecutive runs (normally five seconds apart), or any failed
run. Check the writer before intervening. No temporary file is auto-removed.
Transfers written directly to final names have no completion signal. The scanner
cannot guarantee their atomic visibility or hide changes to already live aliases.

For a publisher-only update, first verify the host backup including the old
script and reviewed plan. Run the Linux tests and the candidate's
`publish --dry-run --plan /etc/onlineresults/plan001.json`. Resolve failures
before replacing the installed script atomically with the same owner and mode.
Observe two timer runs in the service journal and verify existing public URLs.
Roll back just the script if needed. Do not rerun the migration or replace data.

## Install publication

Install `publisher.py` root-owned `0755` at
`/usr/local/lib/onlineresults/publisher.py`. Keep the reviewed external plan at
`/etc/onlineresults/plan001.json` (root-only `0600`, parent `0700`). This permanent
plan supplies date exceptions and original-only catalog policy for legacy names;
the shared backup requires and archives this plan and installed publisher as soon
as `.events` exists. Missing recovery metadata fails the backup. Install these
before migration and verify their archive contents. Install the service/timer under
`/etc/systemd/system`, run `systemctl daemon-reload`, manually start and check
`onlineresults-publisher.service`, then enable
`systemctl enable --now onlineresults-publisher.timer`. Check journal failures
and actual alias creation, not merely timer activation. No new Python packages
or application restart are needed. Both migration and timer use the same flock
at `/run/lock/onlineresults-publisher.lock`; overrides cannot be changed by SFTP.

## Restore

Before uploads resume, a failed cutover can be recovered in a frozen window from
the verified backup: restore the previous mount/config and reviewed original
directory layout/metadata, then verify every old URL. Inspect moved data and
relative links before any manual recovery; never overwrite competing paths.
After writers reopen, do not restore an old complete tree over newer results.
Keep the current state, preserve both versions, plan a merge under a new quiet
window and validate contents and URLs independently. Stop the publication timer
during any recovery and retain the immutable migration plan and verified backup.

## Tests

On Linux: `cd deploy/onlineresults && python3 -m unittest -v test_publisher`.
All fixtures use temporary synthetic directories; they exercise byte preservation,
old/wrong-season/original-only aliases, empty uploads, multi-day dates, atomic
no-overwrite moves, idempotency/resume, collisions, source changes, symlink/path
escape rejection, permission layout and mutation-free dry-run.

## Контроль публикации
Обновлять вместе скрипт и onlineresults-publisher.service, затем daemon-reload.
Задание хранит только счётчики и время в /run/onlineresults-publisher/status.json.
Дежурный отслеживает journalctl -fu onlineresults-publisher -p err. При сбое
сигнал немедленный, при непрерывном ожидании начиная со второго цикла.
Одна запись на переход в инцидент. Если таймер не работает или отметка старше
120 секунд, проверить юнит отдельно. Сначала проверить завершение загрузки
и соответствие календарю, при коллизии сохранить оба объекта. После исправления
проверить alert=false, целевые URL и повторный проход. Не удалять чужие каталоги.
