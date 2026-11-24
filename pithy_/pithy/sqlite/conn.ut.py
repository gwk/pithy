# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

import sqlite3
import sys
from contextlib import closing
from threading import Thread
from typing import Any, Callable

from pithy.sqlite.conn import _backoff_ceiling, _is_exc_sqlite_busy_family, Conn, is_interrupt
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


endless = 'WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT COUNT(*) FROM r'
bounded = 'WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 100000) SELECT COUNT(*) FROM r'


def run_interrupted(conn:Conn, sql:str) -> str:
  'Run a statement that is expected to be interrupted and return the reason.'
  try: conn.execute(sql)
  except sqlite3.OperationalError as e:
    if not is_interrupt(e): raise
    return conn.interrupt_reason
  raise AssertionError('Expected the statement to be interrupted.')


# Deadline: a statement that outlasts the limit is interrupted, and the handler is removed on exit.
@utest_run
def _test_deadline() -> None:
  with closing(make_conn()) as conn:
    with conn.deadline(60) as deadline:
      utest(0, conn.execute('SELECT count() FROM t').one_col, _utest_label='query within the deadline')
    utest_val(False, deadline.expired, 'deadline not expired')

    with conn.deadline(0.01) as deadline:
      utest_exc(sqlite3.OperationalError('interrupted'), conn.execute, endless)
      utest('time limit of 0.01 seconds exceeded', run_interrupted, conn, endless)
    utest_val(True, deadline.expired, 'deadline expired')
    utest(100000, conn.execute(bounded).one_col, _utest_label='handler removed on exit')

    # An enclosing deadline stays in force inside a nested one.
    with conn.deadline(0.01) as outer, conn.deadline(60) as inner:
      utest('time limit of 0.01 seconds exceeded', run_interrupted, conn, endless)
    utest_val((True, False), (outer.expired, inner.expired), 'outer deadline expired')


# Progress handlers: all run, any reason interrupts, and each is removed individually.
@utest_run
def _test_progress_handlers() -> None:
  with closing(make_conn()) as conn:
    conn.progress_steps = 100
    steps_seen:list[int] = []
    def counter(steps:int) -> None: steps_seen.append(steps)

    budget = 5000
    def step_budget(steps:int) -> str|None:
      nonlocal budget
      budget -= steps
      return 'step budget exceeded' if budget <= 0 else None

    counting = conn.add_progress_handler(counter)
    with conn.add_progress_handler(step_budget):
      utest('step budget exceeded', run_interrupted, conn, endless)
      utest_val([100] * 50, steps_seen, 'both handlers ran until the interrupt')
      with conn.add_progress_handler(lambda steps: 'second reason'):
        utest('step budget exceeded; second reason', run_interrupted, conn, endless)

    # A changed interval is passed to the handlers.
    steps_seen.clear()
    conn.progress_steps = 1000
    utest(100000, conn.execute(bounded).one_col, _utest_label='remaining handler does not interrupt')
    utest(True, bool, steps_seen, _utest_label='remaining handler called')
    utest({1000}, set, steps_seen, _utest_label='handlers receive the new interval')
    utest_exc(ValueError('Conn.progress_steps must be positive; received 0.'), setattr, conn, 'progress_steps', 0)

    counting.remove()
    counting.remove()
    steps_seen.clear()
    conn.execute(bounded).one_col()
    utest_val([], steps_seen, 'removed handler not called')

    # The standard method is rejected, and leaves the added handlers in force.
    with conn.add_progress_handler(lambda steps: 'guard'):
      for args in [(lambda: 1, 1), (None, 0)]:
        utest_exc(sqlite3.ProgrammingError('Conn.set_progress_handler() is unsupported; use Conn.add_progress_handler().'),
          conn.set_progress_handler, *args)
      utest('guard', run_interrupted, conn, endless)


# Transaction control completes while a handler requests an interrupt.
@utest_run
def _test_progress_handlers_spare_transaction_control() -> None:
  with closing(make_conn()) as conn:
    conn.progress_steps = 1
    armed = False
    with conn.add_progress_handler(lambda steps: 'stop' if armed else None):
      # A pending insert is rolled back when a later statement is interrupted.
      try:
        with conn:
          conn.run_effect('INSERT INTO t (x) VALUES (1)')
          utest(1, conn.execute('SELECT count() FROM t').one_col, _utest_label='insert pending')
          armed = True
          conn.execute('SELECT count() FROM t')
      except sqlite3.OperationalError as e: utest(True, is_interrupt, e)
      else: raise AssertionError('Expected the select to be interrupted.')
      utest_val(False, conn.in_transaction, 'rollback completed')

      # BEGIN and COMMIT are not interrupted; the statement between them is.
      try:
        with conn: utest('stop', run_interrupted, conn, 'SELECT count() FROM t')
      except sqlite3.OperationalError: raise AssertionError('Expected BEGIN and COMMIT to complete.')
      utest_val(False, conn.in_transaction, 'commit completed')

    utest(0, conn.execute('SELECT count() FROM t').one_col, _utest_label='insert rolled back')


# On a shared connection, each thread's exemption for transaction control is independent of the other threads.
@utest_run
def _test_progress_suspension_is_per_thread() -> None:
  with closing(Conn(':memory:', mode='memory', check_same_thread=False)) as conn:
    conn.progress_steps = 1
    result:list[Any] = []
    def other_thread() -> None:
      result.append(run_interrupted(conn, 'SELECT 42'))
      # Overlapping transaction control on this thread, as when both threads retry BEGIN IMMEDIATE.
      conn._progress_local.suspended = True
      result.append(conn.execute('SELECT 42').one_col())
      conn._progress_local.suspended = False

    with conn.deadline(0):
      conn._progress_local.suspended = True # As `Conn.__enter__` does while it retries BEGIN IMMEDIATE.
      try:
        utest(42, conn.execute('SELECT 42').one_col, _utest_label='exempt on the suspending thread')
        thread = Thread(target=other_thread)
        thread.start()
        thread.join()
        utest_val(['time limit of 0 seconds exceeded', 42], result, 'other thread: handlers kept, then its own exemption')
        utest(42, conn.execute('SELECT 42').one_col, _utest_label='still exempt after the other thread finished')
      finally:
        conn._progress_local.suspended = False
      utest('time limit of 0 seconds exceeded', run_interrupted, conn, 'SELECT 42')


# A failed close leaves the connection open, so later handlers are still installed.
@utest_run
def _test_failed_close() -> None:
  with closing(make_conn()) as conn:
    error:list[BaseException] = []
    def close() -> None:
      try: conn.close()
      except sqlite3.ProgrammingError as e: error.append(e)
    thread = Thread(target=close)
    thread.start()
    thread.join()
    utest(1, len, error, _utest_label='close rejected from another thread')
    utest_val(False, conn.closed, 'connection still open')
    conn.progress_steps = 1
    with conn.deadline(0):
      utest('time limit of 0 seconds exceeded', run_interrupted, conn, 'SELECT 42')
  utest_val(True, conn.closed, 'closed after a successful close')


# A registration change that SQLite rejects leaves the previous state in force.
@utest_run
def _test_progress_registration_wrong_thread() -> None:
  def in_thread(fn:Callable[[],Any]) -> BaseException|None:
    result:list[BaseException] = []
    def run() -> None:
      try: fn()
      except BaseException as e: result.append(e)
    thread = Thread(target=run)
    thread.start()
    thread.join()
    return result[0] if result else None

  with closing(make_conn()) as conn:
    conn.progress_steps = 100
    registration = conn.add_progress_handler(lambda steps: 'guard')
    utest(sqlite3.ProgrammingError, type, in_thread(registration.remove))
    utest('guard', run_interrupted, conn, endless)
    utest(sqlite3.ProgrammingError, type, in_thread(lambda: setattr(conn, 'progress_steps', 7)))
    utest_val(100, conn.progress_steps, 'interval unchanged')
    registration.remove()

    utest(sqlite3.ProgrammingError, type, in_thread(lambda: conn.add_progress_handler(lambda steps: 'stray')))
    utest(100000, conn.execute(bounded).one_col, _utest_label='rejected handlers not registered')
    registration = conn.add_progress_handler(lambda steps: None)
    utest(100000, conn.execute(bounded).one_col, _utest_label='rejected handlers not called later')
    registration.remove()


# Conn.interrupt clears the reason left by an earlier progress handler.
@utest_run
def _test_interrupt_clears_reason() -> None:
  with closing(make_conn()) as conn:
    with conn.deadline(0.01):
      utest('time limit of 0.01 seconds exceeded', run_interrupted, conn, endless)
    conn.interrupt()
    utest_val('', conn.interrupt_reason)


# A handler that raises or returns a non-string is reported to the unraisable hook, and the statement is interrupted.
@utest_run
def _test_progress_handler_bugs() -> None:
  reported:list[Any] = []
  prev_hook = sys.unraisablehook
  sys.unraisablehook = reported.append
  try:
    with closing(make_conn()) as conn:
      def raises(steps:int) -> None: raise KeyError('bug')
      with conn.add_progress_handler(raises), conn.add_progress_handler(lambda steps: 'other reason'):
        utest('progress handler raised KeyError; other reason', run_interrupted, conn, endless)
      with conn.add_progress_handler(lambda steps: False): # type: ignore[arg-type, return-value]
        utest('progress handler raised TypeError', run_interrupted, conn, endless)
  finally:
    sys.unraisablehook = prev_hook
  utest_val([KeyError, TypeError], [args.exc_type for args in reported], 'reported exception types')
  utest_val('Exception ignored in sqlite progress handler', reported[0].err_msg)
