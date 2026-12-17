# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from dataclasses import replace
from hashlib import sha1
from os import chmod, environ, geteuid
from shutil import copyfile, which
from tempfile import mkdtemp, TemporaryDirectory
from time import sleep, tzset
from unittest.mock import patch

from pithy.date import DateTime, TimeDelta
from pithy.fs import file_stat, is_file, path_exists, remove_file_if_exists
from pithy.logs import adjust_log_level
from pithy.sqlite import Conn
from pithy.sqlite.backup import (backup_and_upload, BackupConfig, BackupFileConfig, clear_trigger_file, create_local_backup,
  downloaded_suffix, interval_slot, main_entry, maybe_create_local_backup, maybe_upload, parse_db_names, require_backups_dir,
  restore_all, restore_db, stat_trigger_file, StoredVersion, sync_interval_for, syncts_suffix, upload_interval_for,
  uploadts_suffix, write_trigger_file)
from pithy.sqlite.database import Database, DbConfig
from pithy.tz import now_utc
from utest import utest, utest_exc, utest_val, utest_val_ne


class FakeStore:
  'In-memory BackupStore implementation for testing.'

  def __init__(self) -> None:
    self.name = 'fake'
    self.versions:dict[str,list[StoredVersion]] = {}
    self.contents:dict[str,bytes] = {}
    self.download_count = 0

  def upload(self, path:str, obj_key:str) -> bool:
    with open(path, 'rb') as f:
      data = f.read()
    key = f'{obj_key}#{len(self.versions.setdefault(obj_key, []))}'
    version = StoredVersion(key=key, obj_key=obj_key, size=len(data), sha1=sha1(data).hexdigest(), uploaded_at=now_utc())
    self.versions[obj_key].append(version)
    self.contents[key] = data
    return True

  def list_versions(self, obj_key:str) -> list[StoredVersion]:
    return list(self.versions.get(obj_key, ()))

  def download(self, version:StoredVersion, dst_path:str) -> bool:
    self.download_count += 1
    with open(dst_path, 'wb') as f:
      f.write(self.contents[version.key])
    return True


def read_rows(path:str) -> list[str]:
  with Conn(path, mode='ro').closing() as conn:
    return [row[0] for row in conn.run('SELECT x FROM T ORDER BY x')]


# Interval slots.

# The system timezone is used by default; force it to US/Pacific to test the DST behavior.
environ['TZ'] = 'US/Pacific'
tzset()

hour = 3600.0
day = 24 * hour


def slot(dt_str:str, *, interval:float, use_utc:bool=False) -> int:
  'Compute the interval slot of an ISO datetime string.'
  return interval_slot(DateTime.fromisoformat(dt_str), interval=interval, use_utc=use_utc)


def slots_from(dt_str:str, *, count:int, step:TimeDelta, interval:float, use_utc:bool=False) -> list[int]:
  'Compute the slots of `count` instants spaced `step` apart in elapsed time, starting at ISO datetime `dt_str`.'
  start = DateTime.fromisoformat(dt_str)
  return [interval_slot(start + step*i, interval=interval, use_utc=use_utc) for i in range(count)]


# Slots tile the timeline: instants less than one interval apart share a slot, and the next interval is the next slot.
utest(slot('2026-03-01T13:00:00+00:00', interval=hour), slot, '2026-03-01T13:59:59+00:00', interval=hour,
  _utest_label='one hour is one slot')
utest(slot('2026-03-01T13:00:00+00:00', interval=hour) + 1, slot, '2026-03-01T14:00:00+00:00', interval=hour,
  _utest_label='the next hour is the next slot')
utest(slot('2026-03-01T13:30:00+00:00', interval=day, use_utc=True), slot, '2026-03-01T23:59:59+00:00', interval=day,
  use_utc=True, _utest_label='one UTC day is one slot')
utest(slot('2026-03-01T13:30:00+00:00', interval=day, use_utc=True) + 1, slot, '2026-03-02T00:00:00+00:00', interval=day,
  use_utc=True, _utest_label='UTC daily slots begin at UTC midnight')

# The time grid is offset by the system timezone's notion of standard-time.
# The phase does not move under daylight saving, so it holds on both transition days and in between.
for date_str in ('2026-03-08', '2026-07-01', '2026-11-01'):
  utest(slot(f'{date_str}T07:59:59+00:00', interval=day) + 1, slot, f'{date_str}T08:00:00+00:00', interval=day,
    _utest_label=f'{date_str}: the daily slot begins at 00:00 PST (08:00 UTC)')

# Every elapsed hour is its own slot across both daylight saving transitions:
# the spring forward skips none of the 23 hours of its local day, and the fall back merges none of the 25 of its own.
spring_hourly = slots_from('2026-03-08T00:00:00-08:00', count=23, step=TimeDelta(hours=1), interval=hour)
utest_val(list(range(spring_hourly[0], spring_hourly[0]+23)), spring_hourly,
  'spring forward: 23 elapsed hours are 23 consecutive slots')

fall_hourly = slots_from('2026-11-01T00:00:00-07:00', count=25, step=TimeDelta(hours=1), interval=hour)
utest_val(list(range(fall_hourly[0], fall_hourly[0]+25)), fall_hourly,
  'fall back: 25 elapsed hours are 25 consecutive slots')

# A daily interval likewise advances by exactly one slot per 24 elapsed hours across either transition,
# so a 23-hour local day and a 25-hour one each still upload once.
for transition_date, offset in (('2026-03-08', '-08:00'), ('2026-11-01', '-07:00')):
  daily = slots_from(f'{transition_date}T00:00:00{offset}', count=3, step=TimeDelta(days=1), interval=day)
  utest_val(list(range(daily[0], daily[0]+3)), daily, f'{transition_date}: daily slots across the transition')

# An interval longer than a day is equally periodic; the grid is anchored to the Sunday preceding the epoch,
# so Pacific weekly slots begin at 00:00 PST on Sundays. The anchor offset is a whole number of days,
# so it does not disturb the daily and hourly positions asserted above.
utest(slot('2026-01-03T23:59:59-08:00', interval=7*day) + 1, slot, '2026-01-04T00:00:00-08:00', interval=7*day,
  _utest_label='weekly slots begin at 00:00 PST on Sunday')
weekly = slots_from('2026-01-04T00:00:00-08:00', count=4, step=TimeDelta(days=7), interval=7*day)
utest_val(list(range(weekly[0], weekly[0]+4)), weekly, 'weekly slots advance by one per 7 elapsed days')

# The standard-time phase holds for multi-day intervals too, so under daylight saving the boundary is 01:00 local.
utest(slot('2026-03-15T00:59:59-07:00', interval=7*day) + 1, slot, '2026-03-15T01:00:00-07:00', interval=7*day,
  _utest_label='a weekly slot under daylight saving begins at 01:00 PDT (00:00 PST)')

# An interval must be positive.
utest_exc(ValueError, slot, '2026-03-01T00:00:00+00:00', interval=0.0)
utest_exc(ValueError, slot, '2026-03-01T00:00:00+00:00', interval=-hour)


with adjust_log_level('warn'): # Silence the info-level logging that the backup engine emits for each operation.

  # Set up a database group with one table and a row.
  data_dir = mkdtemp(prefix='backup_ut_data')
  backups_dir = mkdtemp(prefix='backup_ut_backups')
  db_config = DbConfig(names=('main',), data_dir=data_dir)
  Database.initialize(db_config)

  with Database.rw(db_config) as db:
    c = db.conn.cursor()
    c.run('CREATE TABLE T (x TEXT)')
    c.run("INSERT INTO T VALUES ('original')")


  # Name validation.
  utest(('main',), parse_db_names, ['main'], config=db_config)
  utest(('main',), parse_db_names, ['all'], config=db_config)
  utest_exc(SystemExit, parse_db_names, ['bogus'], config=db_config)
  utest_exc(SystemExit, parse_db_names, ['all', 'main'], config=db_config)


  # Vacuum backup produces an artifact in the backups dir.
  store = FakeStore()
  mutated_names:list[str] = []
  fixed_up_paths:list[str] = []

  def mutate_restored(path:str, name:str) -> None:
    mutated_names.append(name)
    with Conn(path, mode='rw').closing() as conn:
      conn.cursor().run("INSERT INTO T VALUES ('mutated')")

  backup_config = BackupConfig(db_config=db_config, backups_dir=backups_dir,
    files=dict(_=BackupFileConfig(sync_interval=hour, upload_interval=hour)),
    make_save_store=lambda: store, make_restore_store=lambda source: store, mutate_restored=mutate_restored,
    fix_data_file_perms=fixed_up_paths.append)

  def config_interval_s(upload_interval:float|str|None) -> float|None:
    'Construct a config whose default interval is `upload_interval` and return the interval resolved for "main".'
    config = BackupConfig(db_config=db_config, backups_dir=backups_dir,
      files=dict(_=BackupFileConfig(sync_interval=0.0, upload_interval=upload_interval)))
    return upload_interval_for(config, 'main')

  # The configured interval must be non-negative; None disables uploads; 0 uploads on every run.
  utest(hour, config_interval_s, hour, _utest_label='float interval')
  utest(None, config_interval_s, None, _utest_label='None interval')
  utest(0.0, config_interval_s, 0.0, _utest_label='zero interval uploads every run')
  utest_exc(ValueError, config_interval_s, -hour)

  # A configured interval string is parsed to seconds as a timespan.
  utest(1800.0, config_interval_s, '30m', _utest_label='timespan string interval')
  utest_exc(ValueError, config_interval_s, 'bogus')
  utest(0.0, config_interval_s, '0s', _utest_label='zero timespan string uploads every run')
  utest_exc(ValueError, config_interval_s, '-1h')
  utest_exc(ValueError, config_interval_s, 'never')

  # Every database must be covered, by its own entry or by the default; an uncovered one is an error, not an implied default.
  utest_exc(ValueError, BackupConfig, db_config=db_config, backups_dir=backups_dir, files={})
  utest_exc(ValueError, BackupConfig, db_config=replace(db_config, names=('main','aux')), backups_dir=backups_dir,
    files=dict(main=BackupFileConfig(sync_interval=None, upload_interval=None)))

  # The passed interval is preserved as passed; only the private normalized field holds seconds.
  utest_val('30m', BackupFileConfig(sync_interval='30m', upload_interval='30m').upload_interval, 'upload_interval preserved')

  # The normalized fields are derived, so passing one is an error rather than a value that is silently discarded.
  utest_exc(TypeError, BackupFileConfig, sync_interval=None, upload_interval='30m', _upload_interval_s=1800.0)

  # A sync interval is validated like an upload interval; `None` means never, and `0` means "sync on every run".
  utest_val(1800.0, BackupFileConfig(sync_interval='30m', upload_interval=None)._sync_interval_s, 'sync_interval normalized')
  utest_val(None, BackupFileConfig(sync_interval=None, upload_interval=None)._sync_interval_s, 'sync_interval None means never')
  utest_val(0.0, BackupFileConfig(sync_interval=0.0, upload_interval=None)._sync_interval_s, 'sync_interval zero means every run')
  utest_exc(ValueError, BackupFileConfig, sync_interval=-hour, upload_interval=None)
  utest_exc(ValueError, BackupFileConfig, sync_interval='bogus', upload_interval=None)

  # An upload interval shorter than the sync interval would repeatedly upload the same artifact, so it is rejected.
  # A None (never) sync interval is the degenerate case: it requires a None upload interval.
  utest_exc(ValueError, BackupFileConfig, sync_interval=None, upload_interval=hour)
  utest_exc(ValueError, BackupFileConfig, sync_interval=day, upload_interval=hour)
  utest_exc(ValueError, BackupFileConfig, sync_interval='1d', upload_interval='1h')
  utest_val(day, BackupFileConfig(sync_interval=hour, upload_interval=day)._upload_interval_s, 'longer upload interval allowed')
  utest_val(hour, BackupFileConfig(sync_interval=hour, upload_interval=hour)._upload_interval_s, 'equal intervals allowed')

  # Sync intervals resolve per database just as upload intervals do.
  utest(hour, sync_interval_for, backup_config, 'main')
  utest(day, sync_interval_for,
    replace(backup_config, files=dict(_=BackupFileConfig(sync_interval=day, upload_interval=day))), 'main')

  vacuum_path = create_local_backup(backup_config, 'main', method='vacuum')
  utest_val(f'{backups_dir}/main.db', vacuum_path, 'vacuum artifact path')
  utest(['original'], read_rows, vacuum_path, _utest_label='vacuum artifact rows')


  # Upload intervals: the first upload writes the uploadts sidecar file, and the next timestamp in the same slot skips.
  utest(True, maybe_upload, store, vacuum_path, 'main.db', interval=hour, _utest_label='initial upload')
  utest(True, is_file, vacuum_path + uploadts_suffix, follow=True, _utest_label='uploadts written')
  utest(False, maybe_upload, store, vacuum_path, 'main.db', interval=hour, _utest_label='gated upload skipped')
  utest(False, maybe_upload, store, vacuum_path, 'main.db', interval=None, _utest_label='interval None never uploads')
  utest(1, len, store.versions['main.db'], _utest_label='store version count')

  # An interval of zero uploads on every call, ignoring the sidecar file.
  utest(True, maybe_upload, store, vacuum_path, 'main.db', interval=0.0, _utest_label='zero interval uploads')
  utest(True, maybe_upload, store, vacuum_path, 'main.db', interval=0.0, _utest_label='zero interval uploads again')
  utest(3, len, store.versions['main.db'], _utest_label='store version count after zero-interval uploads')

  # `force` uploads regardless of the interval and the sidecar file.
  utest(True, maybe_upload, store, vacuum_path, 'main.db', interval=hour, force=True,
    _utest_label='force uploads within the slot')
  utest(True, maybe_upload, store, vacuum_path, 'main.db', interval=None, force=True, _utest_label='force uploads despite None')
  utest(5, len, store.versions['main.db'], _utest_label='store version count after the forced uploads')


  # Sync intervals gate the production of the local artifact, recorded by the adjacent syncts sidecar file.
  # Each vacuum backup writes a new file, so the inode identifies the artifact that a call produced.
  utest(vacuum_path, maybe_create_local_backup, backup_config, 'main', method='vacuum', interval=hour, _utest_label='sync path')
  utest(True, is_file, vacuum_path + syncts_suffix, follow=True, _utest_label='syncts written')
  synced_ino = file_stat(vacuum_path, follow=True).st_ino

  maybe_create_local_backup(backup_config, 'main', method='vacuum', interval=hour)
  utest_val(synced_ino, file_stat(vacuum_path, follow=True).st_ino, 'a gated sync leaves the artifact in place')

  maybe_create_local_backup(backup_config, 'main', method='vacuum', interval=hour, force=True)
  forced_ino = file_stat(vacuum_path, follow=True).st_ino
  utest_val_ne(synced_ino, forced_ino, 'force produces a fresh artifact within the slot')

  maybe_create_local_backup(backup_config, 'main', method='vacuum', interval=None)
  utest_val(forced_ino, file_stat(vacuum_path, follow=True).st_ino, 'a None interval leaves the existing artifact in place')

  maybe_create_local_backup(backup_config, 'main', method='vacuum', interval=0.0)
  utest_val_ne(forced_ino, file_stat(vacuum_path, follow=True).st_ino, 'a zero interval produces on every call')

  # A None interval never produces, even when the artifact is missing; a positive interval always produces a missing artifact.
  remove_file_if_exists(vacuum_path)
  utest(vacuum_path, maybe_create_local_backup, backup_config, 'main', method='vacuum', interval=None,
    _utest_label='path returned')
  utest(False, path_exists, vacuum_path, follow=False, _utest_label='a None interval does not produce a missing artifact')
  maybe_create_local_backup(backup_config, 'main', method='vacuum', interval=hour)
  utest(True, path_exists, vacuum_path, follow=False, _utest_label='a missing artifact is produced despite a fresh syncts')


  # The two intervals are independent: a run whose sync is gated still uploads the existing artifact.
  gated_sync_config = replace(backup_config, files=dict(_=BackupFileConfig(sync_interval=day, upload_interval=day)))
  remove_file_if_exists(vacuum_path + uploadts_suffix) # Make the upload due; the sync just ran, so it is not.
  gated_ino = file_stat(vacuum_path, follow=True).st_ino
  version_count = len(store.versions['main.db'])
  backup_and_upload(gated_sync_config, ['main'], method='vacuum')
  utest_val(gated_ino, file_stat(vacuum_path, follow=True).st_ino, 'the gated sync does not reproduce the artifact')
  utest(version_count + 1, len, store.versions['main.db'], _utest_label='the existing artifact is uploaded')


  # Upload intervals resolve per database; the `_` entry is the default and None means never.
  # The per-database keys must name databases in the group, so these use a config with more than one name.
  multi_config = replace(backup_config, db_config=replace(db_config, names=('main','aux','logs')))
  intervals_config = replace(multi_config, files=dict(_=BackupFileConfig(sync_interval=hour, upload_interval=hour),
    aux=BackupFileConfig(sync_interval=day, upload_interval=day),
    logs=BackupFileConfig(sync_interval=None, upload_interval=None)))
  utest(hour, upload_interval_for, intervals_config, 'main')
  utest(day, upload_interval_for, intervals_config, 'aux')
  utest(None, upload_interval_for, intervals_config, 'logs')

  # Naming every database is the alternative to a default entry.
  named_config = replace(multi_config, files=dict(main=BackupFileConfig(sync_interval=hour, upload_interval=hour),
    aux=BackupFileConfig(sync_interval=day, upload_interval=day),
    logs=BackupFileConfig(sync_interval=None, upload_interval=None)))
  utest(hour, upload_interval_for, named_config, 'main')
  utest(None, upload_interval_for, named_config, 'logs')

  # Per-database intervals are parsed and validated like the default.
  strs_config = replace(multi_config, files=dict(_=BackupFileConfig(sync_interval='1h', upload_interval='1h'),
    aux=BackupFileConfig(sync_interval='1d', upload_interval='1d')))
  utest(hour, upload_interval_for, strs_config, 'main')
  utest(day, upload_interval_for, strs_config, 'aux')
  utest_val(0.0, BackupFileConfig(sync_interval=0.0, upload_interval=0.0)._upload_interval_s,
    'upload_interval zero means every run')
  utest_val(0.0, BackupFileConfig(sync_interval=0.0, upload_interval='0s')._upload_interval_s,
    'upload_interval zero timespan means every run')
  utest_exc(ValueError, BackupFileConfig, sync_interval=0.0, upload_interval=-hour)
  utest_exc(ValueError, BackupFileConfig, sync_interval=0.0, upload_interval='bogus')

  # A key that does not name a database in the group is an error, not a silent fallback to the default entry.
  utest_exc(ValueError, replace, backup_config, files={'aux': BackupFileConfig(sync_interval=hour, upload_interval=hour)})
  utest_exc(ValueError, replace, multi_config,
    files={'aux': BackupFileConfig(sync_interval=day, upload_interval=day),
      'bogus': BackupFileConfig(sync_interval=hour, upload_interval=hour)})

  # `_` is reserved as the default key, so it cannot also name a database.
  utest_exc(ValueError, replace, db_config, names=('main', '_'))


  # Triggers: a marker requests an upload regardless of the interval, and is cleared once the upload succeeds.
  # Uploads are otherwise disabled entirely.
  trigger_config = replace(backup_config, files=dict(_=BackupFileConfig(sync_interval=None, upload_interval=None)))
  utest(None, stat_trigger_file, trigger_config, 'main')

  trigger_file = write_trigger_file(trigger_config, 'main')
  utest_val(f'{backups_dir}/main.backuptrigger', trigger_file, 'trigger path')
  utest(True, is_file, trigger_file, follow=True, _utest_label='trigger written')

  version_count = len(store.versions['main.db'])
  backup_and_upload(trigger_config, ['main'], method='vacuum')
  utest(version_count + 1, len, store.versions['main.db'], _utest_label='trigger uploads despite uploads being disabled')
  utest(False, path_exists, trigger_file, follow=False, _utest_label='trigger cleared after a successful upload')

  # Without a trigger, the same config uploads nothing.
  backup_and_upload(trigger_config, ['main'], method='vacuum')
  utest(version_count + 1, len, store.versions['main.db'], _utest_label='no trigger, no upload')

  # A trigger rewritten after it was claimed is a second request; it must survive the run that was already in flight.
  write_trigger_file(trigger_config, 'main')
  claimed = stat_trigger_file(trigger_config, 'main')
  assert claimed is not None
  sleep(0.01) # So that the rewrite differs in mtime, even if it happens to reuse the freed inode.
  write_trigger_file(trigger_config, 'main')
  clear_trigger_file(trigger_config, 'main', claimed)
  utest(True, is_file, trigger_file, follow=True, _utest_label='a trigger rewritten during the run is not cleared')

  # The next run consumes it.
  backup_and_upload(trigger_config, ['main'], method='vacuum')
  utest(version_count + 2, len, store.versions['main.db'], _utest_label='the surviving trigger uploads on the next run')
  utest(False, path_exists, trigger_file, follow=False, _utest_label='the surviving trigger is then cleared')

  # A failed upload leaves the trigger in place for the next run.
  write_trigger_file(trigger_config, 'main')
  failing_store = FakeStore()
  failing_store.upload = lambda path, obj_key: False # type: ignore[method-assign]
  backup_and_upload(replace(trigger_config, make_save_store=lambda: failing_store), ['main'], method='vacuum')
  utest(True, is_file, trigger_file, follow=True, _utest_label='a failed upload leaves the trigger in place')
  remove_file_if_exists(trigger_file)


  # Restore: replaces the canonical file with the latest uploaded version and applies the mutation hook.
  with Database.rw(db_config) as db:
    c = db.conn.cursor()
    c.run("INSERT INTO T VALUES ('post-backup')") # A local change that the restore must discard.

  with db_config.exclusive_lock():
    utest(True, restore_db, backup_config, store, 'main', _utest_label='restore succeeds')

  utest(['mutated', 'original'], read_rows, db_config.path('main'), _utest_label='restored rows')
  utest_val(['main'], mutated_names, 'mutation hook called')
  utest_val(1, store.download_count, 'download count')
  utest_val(True, db_config.path('main') in fixed_up_paths, 'canonical path fixed up')

  downloaded_paths = [p for p in fixed_up_paths if p.endswith(downloaded_suffix)]
  utest(1, len, downloaded_paths, _utest_label='one .downloaded artifact fixed up')
  utest(True, path_exists, downloaded_paths[0], follow=False, _utest_label='.downloaded cache file exists')


  # A second restore of the same version reuses the verified .downloaded cache without downloading.
  with db_config.exclusive_lock():
    utest(True, restore_db, backup_config, store, 'main', _utest_label='cached restore succeeds')
  utest_val(1, store.download_count, 'cached restore does not download')


  # Local restore resolves store labels and validates them through the configured factory.
  class LocalStore(FakeStore):
    def list_versions(self, obj_key:str) -> list[StoredVersion]:
      raise AssertionError('Local restore must not list remote versions.')

    def download(self, version:StoredVersion, dst_path:str) -> bool:
      raise AssertionError('Local restore must not download.')

  selected_labels:list[str|None] = []

  def make_local_store(label:str|None) -> LocalStore:
    selected_labels.append(label)
    if label == 'forbidden': raise ValueError('Restore forbidden by configuration.')
    local_store = LocalStore()
    local_store.name = 'app-backup-prod' if label == 'prod' else label or 'fake'
    return local_store

  local_config = replace(backup_config, make_restore_store=make_local_store)
  cached_path = downloaded_paths[0]
  hidden_path = cached_path + '.hidden'
  copyfile(cached_path, hidden_path)
  remove_file_if_exists(cached_path)
  utest_exc(SystemExit(1), restore_all, local_config, ['main'], local=True, store_name='fake')
  utest(['mutated', 'original'], read_rows, db_config.path('main'), _utest_label='missing download leaves database intact')
  copyfile(hidden_path, cached_path)
  remove_file_if_exists(hidden_path)

  # Select the newest backup within the explicit store, regardless of download order.
  newer_path = f'{db_config.path("main")}.app-backup-prod_2099-01-02_03_04{downloaded_suffix}'
  older_path = f'{db_config.path("main")}.app-backup-prod_2098-01-02_03_04{downloaded_suffix}'
  copyfile(cached_path, newer_path)
  with Conn(newer_path, mode='rw').closing() as conn:
    conn.cursor().run("INSERT INTO T VALUES ('newer')")
  copyfile(cached_path, older_path)
  with patch('pithy.cmdparse.sys_argv', ['backup', 'restore', '-local', '-store', 'prod', 'main']):
    main_entry(local_config)
  utest_val(['fake', 'prod'], selected_labels, 'CLI passes the store label to the factory')
  utest(['mutated', 'newer', 'original'], read_rows, db_config.path('main'), _utest_label='CLI restores newest local backup')
  utest(['newer', 'original'], read_rows, newer_path, _utest_label='local cache stays pristine')
  utest_val(1, store.download_count, 'local restore does not download')
  utest(True, is_file, db_config.manifest_path, follow=True, _utest_label='local restore writes manifest')
  # Switching stores repeatedly preserves each pristine cache and never selects another store's newer backup.
  for selected_store, expected in [('fake', ['mutated', 'original']), ('prod', ['mutated', 'newer', 'original']),
   ('fake', ['mutated', 'original'])]:
    restore_all(local_config, ['main'], local=True, store_name=selected_store)
    utest(expected, read_rows, db_config.path('main'), _utest_label=f'restore from {selected_store}')
  # Omitting the label uses the factory default, just as a remote restore does.
  with patch('pithy.cmdparse.sys_argv', ['backup', 'restore', '-local', 'main']):
    main_entry(local_config)
  utest_val(None, selected_labels[-1], 'factory receives the default label')
  utest(['mutated', 'original'], read_rows, db_config.path('main'), _utest_label='default store restored')
  utest_exc(ValueError('Restore forbidden by configuration.'), restore_all, local_config, ['main'],
    local=True, store_name='forbidden')
  utest_exc(SystemExit('error: backup config has no restore store factory; cannot restore.'), restore_all,
    replace(local_config, make_restore_store=None), ['main'], local=True, store_name='prod')
  utest_exc(SystemExit(1), restore_all, local_config, ['main'], local=True, store_name='missing')
  utest_exc(SystemExit(1), restore_all, local_config, ['main'], local=True, store_name='pro')
  utest(['mutated', 'original'], read_rows, db_config.path('main'), _utest_label='failed selection leaves database intact')

  # Only save and trigger use the backups dir; restore works without it.
  # This comes last in the section because the restore replaces the database contents.
  no_backups_config = replace(local_config, backups_dir=f'{backups_dir}/missing')
  no_backups_error = SystemExit(
    f"error: backups dir is not accessible: '{backups_dir}/missing'; No such file or directory.")
  utest_exc(no_backups_error, backup_and_upload, no_backups_config, ['main'], method='vacuum')
  utest_exc(no_backups_error, write_trigger_file, no_backups_config, 'main')
  file_path = db_config.path('main')
  utest_exc(SystemExit(f'error: backups dir is not a directory: {file_path!r}.'), require_backups_dir,
    replace(local_config, backups_dir=file_path))
  utest_exc(SystemExit(f"error: backups dir is not accessible: '{file_path}/sub'; Not a directory."), require_backups_dir,
    replace(local_config, backups_dir=f'{file_path}/sub'))
  with TemporaryDirectory() as perms_dir:
    perms_config = replace(local_config, backups_dir=perms_dir)
    perms_error = SystemExit(f'error: backups dir requires write and search permissions: {perms_dir!r}.')
    try:
      for mode in (0o700, 0o300): # Directory read permission is not required.
        chmod(perms_dir, mode)
        utest(None, require_backups_dir, perms_config)
      if geteuid() != 0: # Root can bypass directory permissions.
        for mode in (0o000, 0o500, 0o600): # Neither permission, no write permission, no search permission.
          chmod(perms_dir, mode)
          utest_exc(perms_error, require_backups_dir, perms_config)
          utest_exc(perms_error, backup_and_upload, perms_config, ['main'], method='vacuum')
          utest_exc(perms_error, write_trigger_file, perms_config, 'main')
    finally:
      chmod(perms_dir, 0o700)
  utest(None, restore_all, no_backups_config, ['main'], local=True, store_name='prod')
  utest(['mutated', 'newer', 'original'], read_rows, db_config.path('main'), _utest_label='restore without a backups dir')

  # The backup predates `aux`, so the restored manifest omits it until its file exists, even if the old manifest listed it.
  aux_db_config = replace(db_config, names=('main', 'aux'))
  aux_config = replace(local_config, db_config=aux_db_config)
  aux_db_config.write_manifest()
  with patch('pithy.sqlite.backup.logW') as log_warn:
    restore_all(aux_config, ['main'], local=True, store_name='prod')
  utest_val(['aux'], log_warn.call_args.kwargs['names'], 'omitted database is logged')
  utest_val(('main',), DbConfig.load_manifest(db_config.data_dir).names, 'manifest omits a database without a file')
  with Conn(aux_db_config.path('aux'), mode='rwc').closing() as conn: conn.run('PRAGMA user_version = 1')
  restore_all(aux_config, ['main'], local=True, store_name='prod')
  utest(True, aux_db_config.is_manifest_current, _utest_label='manifest lists an existing database that was not restored')
  remove_file_if_exists(aux_db_config.path('aux'))
  db_config.write_manifest()

  remove_file_if_exists(newer_path)
  remove_file_if_exists(older_path)


  # A corrupted .downloaded cache file is refused.
  with open(downloaded_paths[0], 'ab') as f:
    f.write(b'garbage')
  with db_config.exclusive_lock():
    utest(False, restore_db, backup_config, store, 'main', _utest_label='corrupt cache refused')


  # A version without a SHA1 cannot be verified.
  sha1less_store = FakeStore()
  sha1less_store.versions['main.db'] = [StoredVersion(key='k0', obj_key='main.db', size=0, sha1=None, uploaded_at=now_utc())]
  with db_config.exclusive_lock():
    utest(False, restore_db, backup_config, sha1less_store, 'main', _utest_label='sha1-less version refused')


  # An empty store has nothing to restore.
  with db_config.exclusive_lock():
    utest(False, restore_db, backup_config, FakeStore(), 'main', _utest_label='empty store refused')


  # Sync backup, if sqlite3_rsync is available.
  if which('sqlite3_rsync'):
    sync_path = create_local_backup(backup_config, 'main', method='sync')
    utest_val(f'{backups_dir}/main.sync.db', sync_path, 'sync artifact path')
    utest_val_ne([], read_rows(sync_path), 'sync artifact has rows')


  # Stop requests are honored between databases, leaving the remaining ones for the next run.
  # This uses a fresh two-database group, because the group above has only `main`.
  stop_data_dir = mkdtemp(prefix='backup_ut_stop_data')
  stop_backups_dir = mkdtemp(prefix='backup_ut_stop_backups')
  stop_db_config = DbConfig(names=('main','aux'), data_dir=stop_data_dir)
  Database.initialize(stop_db_config)
  stop_store = FakeStore()
  stop_config = BackupConfig(db_config=stop_db_config, backups_dir=stop_backups_dir,
    files=dict(_=BackupFileConfig(sync_interval=hour, upload_interval=hour)), make_save_store=lambda: stop_store)

  backup_and_upload(stop_config, ['main','aux'], method='vacuum', should_stop=lambda: True)
  utest(False, path_exists, f'{stop_backups_dir}/main.db', follow=False,
    _utest_label='a stop before the first database does nothing')

  stopped = [False]
  def stop_after_first() -> bool:
    'Report no stop for the first database, then a stop for every one after it.'
    was_stopped = stopped[0]
    stopped[0] = True
    return was_stopped

  backup_and_upload(stop_config, ['main','aux'], method='vacuum', should_stop=stop_after_first)
  utest(True, path_exists, f'{stop_backups_dir}/main.db', follow=False, _utest_label='the database in flight completed')
  utest(False, path_exists, f'{stop_backups_dir}/aux.db', follow=False, _utest_label='the rest were left for the next run')
  utest(['main.db'], sorted, stop_store.versions, _utest_label='only the completed database uploaded')

  backup_and_upload(stop_config, ['main','aux'], method='vacuum')
  utest(True, path_exists, f'{stop_backups_dir}/aux.db', follow=False, _utest_label='the next run picks up where it left off')
