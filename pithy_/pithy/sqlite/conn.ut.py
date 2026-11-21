# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

import sqlite3
from contextlib import closing
from typing import Any

from pithy.sqlite.conn import _backoff_ceiling, _is_exc_sqlite_busy_family, Conn
from utest import utest, utest_exc, utest_run, utest_val


def make_conn() -> Conn:
  'Create an in-memory connection with a single-column table `t`.'
  conn = Conn(':memory:', mode='memory')
  conn.run_effect('CREATE TABLE t (x INT)')
  return conn


# Commit: rows inserted inside a transaction persist, and the timing is recorded.
@utest_run
def _test_commit() -> None:
  with closing(make_conn()) as conn:
    with conn:
      conn.run_effect('INSERT INTO t (x) VALUES (1)')
    utest(1, conn.execute('SELECT count() FROM t').one_col, _utest_label='committed row count')
    utest_val(True, conn.transaction_time > 0, 'transaction_time recorded')


# Rollback: an exception inside the transaction undoes the insert and is annotated with timing.
@utest_run
def _test_rollback() -> None:
  with closing(make_conn()) as conn:
    class Boom(Exception): pass
    try:
      with conn:
        conn.run_effect('INSERT INTO t (x) VALUES (2)')
        raise Boom()
    except Boom as e:
      utest(True, hasattr, e, 'transaction_time', _utest_label='exception annotated with transaction_time attribute')
      utest(True, any, ('transaction_time' in note for note in e.__notes__),
        _utest_label='exception annotated with timing note')
    utest(0, conn.execute('SELECT count() FROM t').one_col, _utest_label='rolled-back row count')


# A Conn can be re-entered to run successive independent transactions.
@utest_run
def _test_successive_transactions() -> None:
  with closing(make_conn()) as conn:
    with conn:
      conn.run_effect('INSERT INTO t (x) VALUES (1)')
    with conn:
      conn.run_effect('INSERT INTO t (x) VALUES (2)')
    utest(2, conn.execute('SELECT count() FROM t').one_col, _utest_label='two committed rows')


# An explicit transaction is actually open inside the block: a nested BEGIN raises.
@utest_run
def _test_transaction_is_open() -> None:
  with closing(make_conn()) as conn:
    with conn:
      utest_exc(sqlite3.OperationalError, conn.run_effect, 'BEGIN')


# commit() and rollback() are unsupported in autocommit mode and raise rather than silently no-op.
@utest_run
def _test_commit_rollback_unsupported() -> None:
  with closing(make_conn()) as conn:
    utest_exc(sqlite3.ProgrammingError, conn.commit)
    utest_exc(sqlite3.ProgrammingError, conn.rollback)


# contextlib.closing closes the connection on exit.
@utest_run
def _test_closing() -> None:
  conn = make_conn()
  utest_val(False, conn.closed, 'open before closing')
  with closing(conn):
    pass
  utest_val(True, conn.closed, 'closed after closing')


# execute returns an open, usable cursor; run_effect returns None.
@utest_run
def _test_cursor_lifecycle() -> None:
  with closing(make_conn()) as conn:
    with conn:
      conn.run_effect('INSERT INTO t (x) VALUES (42)')
    cursor = conn.execute('SELECT x FROM t')
    utest(42, cursor.one_col, _utest_label='fetch from open cursor returned by execute')
    cursor.close()
    conn.run_effect('DELETE FROM t')
    utest(0, conn.execute('SELECT count() FROM t').one_col, _utest_label='run_effect applied the statement')


# Re-entering a Conn that already holds a transaction raises.
@utest_run
def _test_reenter_active_transaction_raises() -> None:
  with closing(make_conn()) as conn:
    with conn:
      utest_exc(sqlite3.ProgrammingError, conn.__enter__)


# The read-only path issues a plain BEGIN and never BEGIN IMMEDIATE; the read-write path issues BEGIN IMMEDIATE.
@utest_run
def _test_ro_path_uses_plain_begin() -> None:
  with closing(make_conn()) as conn:
    statements:list[str] = []
    orig = conn.run_effect
    def record(query:str, _db:bool=False, **args:Any) -> None:
      statements.append(query)
      orig(query, **args)
    conn.run_effect = record # type: ignore[method-assign]

    # Read-write path (default mode '').
    with conn: pass
    utest_val(True, 'BEGIN IMMEDIATE' in statements, 'rw path issues BEGIN IMMEDIATE')

    statements.clear()
    conn.mode = 'ro' # Force the read-only path; the in-memory db remains writable so BEGIN/COMMIT still succeed.
    with conn: pass
    utest_val(True, 'BEGIN' in statements, 'ro path issues plain BEGIN')
    utest(False, any, (('IMMEDIATE' in s for s in statements)), _utest_label='ro path does not issue BEGIN IMMEDIATE')


# _is_exc_sqlite_busy_family matches SQLITE_BUSY (5) and SQLITE_BUSY_SNAPSHOT (517), but not other or absent error codes.
@utest_run
def _test_is_exc_sqlite_busy_family() -> None:
  def exc_with_code(code:int|None) -> sqlite3.OperationalError:
    e = sqlite3.OperationalError('test')
    if code is not None: e.sqlite_errorcode = code
    return e
  utest(True, _is_exc_sqlite_busy_family, exc_with_code(5), _utest_label='SQLITE_BUSY is busy')
  utest(True, _is_exc_sqlite_busy_family, exc_with_code(517), _utest_label='SQLITE_BUSY_SNAPSHOT is busy')
  utest(False, _is_exc_sqlite_busy_family, exc_with_code(1), _utest_label='SQLITE_ERROR is not busy')
  utest(False, _is_exc_sqlite_busy_family, exc_with_code(6), _utest_label='SQLITE_LOCKED is not busy')
  utest(False, _is_exc_sqlite_busy_family, exc_with_code(None), _utest_label='no sqlite_errorcode is not busy')


# _backoff_ceiling is the deterministic per-attempt cap (jitter is applied at the call site):
# it starts at base, doubles each attempt, and plateaus at retry_max_sec.
@utest_run
def _test_backoff_ceiling() -> None:
  cap = 0.050
  base = 0.001
  def ceiling(attempt:int) -> float: return _backoff_ceiling(retry_max_sec=cap, retry_base_sec=base, attempt=attempt)
  utest(base, ceiling, 0, _utest_label='ceiling starts at base')
  utest(base * 2, ceiling, 1, _utest_label='ceiling doubles')
  utest(base * 16, ceiling, 4, _utest_label='ceiling grows as base * 2**attempt below cap')
  utest_val(True, ceiling(5) > ceiling(4), 'ceiling grows while below cap')
  utest(cap, ceiling, 10, _utest_label='ceiling plateaus at cap')
  utest(cap, ceiling, 20, _utest_label='ceiling stays at cap')


# __exit__ commits on clean exit, rolls back on exception, and does nothing when no transaction is active.
@utest_run
def _test_exit_transaction_handling() -> None:
  # No active transaction: __exit__ is a no-op for COMMIT/ROLLBACK and does not raise.
  with closing(make_conn()) as conn:
    utest_val(False, conn.in_transaction, 'no transaction before __exit__')
    utest(False, conn.__exit__, None, None, None, _utest_label='__exit__ returns False with no transaction')

  # Clean exit commits.
  with closing(make_conn()) as conn:
    with conn:
      conn.run_effect('INSERT INTO t (x) VALUES (1)')
    utest(1, conn.execute('SELECT count() FROM t').one_col, _utest_label='clean exit committed')

  # Exception rolls back.
  with closing(make_conn()) as conn:
    class Boom(Exception): pass
    try:
      with conn:
        conn.run_effect('INSERT INTO t (x) VALUES (1)')
        raise Boom()
    except Boom: pass
    utest(0, conn.execute('SELECT count() FROM t').one_col, _utest_label='No value committed.')

  # A failed COMMIT rolls back, and the error carries the transaction timing.
  with closing(make_conn()) as conn:
    conn.run_effect('PRAGMA foreign_keys = ON')
    conn.run_effect('CREATE TABLE p (id INTEGER PRIMARY KEY)')
    conn.run_effect('CREATE TABLE c (x INT REFERENCES p(id) DEFERRABLE INITIALLY DEFERRED)')
    try:
      with conn:
        conn.run_effect('INSERT INTO c (x) VALUES (1)') # The deferred violation is reported at COMMIT.
    except sqlite3.IntegrityError as e:
      utest('COMMIT', getattr, e, 'query')
      utest(conn.transaction_time, getattr, e, 'transaction_time')
      utest(True, any, [n.startswith('transaction_time: ') for n in e.__notes__], _utest_label='commit error has the timing note')
    else:
      raise AssertionError('Expected the deferred foreign key violation to fail the commit.')
    utest_val(False, conn.in_transaction, 'failed commit rolled back')
    utest_val(True, conn.transaction_time > 0, 'failed commit recorded transaction_time')
    utest(0, conn.execute('SELECT count() FROM c').one_col, _utest_label='failed commit left no rows')
