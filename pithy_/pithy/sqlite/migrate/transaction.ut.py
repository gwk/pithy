# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from contextlib import closing
from sqlite3 import OperationalError, SQLITE_BUSY
from tempfile import TemporaryDirectory

from pithy.sqlite.conn import Conn
from pithy.sqlite.migrate.transaction import migration_transaction
from utest import utest, utest_run, utest_val


def fks_enabled(conn:Conn) -> bool:
  return bool(conn.run('PRAGMA foreign_keys').one_col())


def migrate_and_report(conn:Conn, *, fail:bool) -> bool:
  'Run an empty migration, optionally failing inside it; return the foreign_keys setting observed inside the migration.'
  inside = None
  try:
    with migration_transaction(conn):
      inside = fks_enabled(conn)
      if fail: raise ValueError('fail')
  except ValueError: pass
  assert inside is not None
  return inside


@utest_run
def _test_foreign_keys_restored() -> None:
  'Foreign keys are off during the migration and restored to their original setting afterwards, even after a failure.'
  for original in (False, True):
    for fail in (False, True):
      with closing(Conn(':memory:', mode='memory')) as conn:
        conn.run_effect(f'PRAGMA foreign_keys = {int(original)}')
        utest(False, migrate_and_report, conn, fail=fail)
        utest(original, fks_enabled, conn)


@utest_run
def _test_busy_commit() -> None:
  'A reader blocking commit leaves the migration rolled back and foreign keys restored.'
  with TemporaryDirectory() as tmp:
    path = f'{tmp}/db'
    with closing(Conn(path, mode='rwc', timeout=0)) as writer, closing(Conn(path, mode='ro')) as reader:
      writer.run_effect('PRAGMA journal_mode = DELETE')
      writer.run_effect('PRAGMA foreign_keys = ON')
      writer.run_effect('CREATE TABLE items (id INTEGER PRIMARY KEY)')
      with reader:
        reader.run_effect('SELECT * FROM items') # Hold a shared lock until the reader transaction ends.
        try:
          with migration_transaction(writer) as c:
            c.execute('INSERT INTO items VALUES (1)')
        except OperationalError as e:
          utest_val(SQLITE_BUSY, e.sqlite_errorcode)
          utest('COMMIT', getattr, e, 'query')
        else:
          raise AssertionError('Expected the reader to block the commit.')

      utest_val(False, writer.in_transaction)
      utest(True, fks_enabled, writer)
      utest(0, writer.run('SELECT count(*) FROM items').one_col)
