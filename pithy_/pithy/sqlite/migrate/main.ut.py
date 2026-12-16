# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

import importlib
import os
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from json import loads
from typing import Any
from unittest.mock import patch

from pithy.fs import make_dirs
from pithy.json import JsonDict
from pithy.logs import adjust_log_level, render_log_json
from pithy.sqlite.database import Database, DbConfig
from pithy.sqlite.migrate.main import main_migrate
from pithy.sqlite.schema import Column, Schema, Table
from utest import utest, utest_exc, utest_run, utest_val


def write_migration(d:str, name:str, content:str) -> None:
  with open(os.path.join(d, name), 'w') as f:
    f.write(content)


_migrations_pkg_counter = 0


@contextmanager
def migrations_pkg() -> Generator[tuple[str,str]]:
  '''
  Create a fresh, importable migrations package in a temp dir and yield (package_name, package_dir).
  See the identical helper in versions.ut.py for details.
  '''
  global _migrations_pkg_counter
  _migrations_pkg_counter += 1
  with tempfile.TemporaryDirectory() as root:
    pkg_name = f'migrate_main_ut_pkg_{_migrations_pkg_counter}'
    pkg_dir = os.path.join(root, pkg_name)
    os.mkdir(pkg_dir)
    open(os.path.join(pkg_dir, '__init__.py'), 'w').close()
    sys.path.insert(0, root)
    importlib.invalidate_caches()
    try:
      yield pkg_name, pkg_dir
    finally:
      try: sys.path.remove(root)
      except ValueError: pass
      for name in [n for n in sys.modules if n == pkg_name or n.startswith(pkg_name + '.')]:
        del sys.modules[name]


def make_group_config(root:str, *, user_version:int|None=None) -> DbConfig:
  'Initialize a two-database group under root and return its config.'
  data_dir = os.path.join(root, 'data')
  make_dirs(data_dir)
  config = DbConfig(names=('main', 'aux'), data_dir=data_dir, user_version=user_version)
  with adjust_log_level('warn'): Database.initialize(config)
  return config


def table_names(config:DbConfig, schema:str='main') -> list[str]:
  with Database.ro(config) as db:
    return [row[0] for row in db.conn.execute(
      f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def utest_migrate_error(exp:str, *args:Any, **kwargs:Any) -> None:
  'Test that main_migrate exits with a reported error message that contains exp.'
  try: main_migrate(*args, **kwargs)
  except SystemExit as e:
    msg = str(e.code)
    utest_val(True, msg.startswith('error: ') and exp in msg, f'exit message: {msg!r}')
  else:
    utest_val(True, False, f'main_migrate did not exit; expected error: {exp!r}')


def check_records(pkg:str, config:DbConfig|None=None) -> list[JsonDict]:
  return migrate_records(pkg, config=config, argv=['check'])


def migrate_records(pkg:str, **kwargs:Any) -> list[JsonDict]:
  'Run main_migrate and return its log records.'
  output = StringIO()
  with redirect_stdout(output), patch('pithy.logs.render_log_fn', render_log_json), adjust_log_level('info'):
    main_migrate(pkg, **kwargs)
  return [loads(line) for line in output.getvalue().splitlines()]


# check: a valid package passes without a config or database.
@utest_run
def _test_check() -> None:
  py = '''\
from pithy.sqlite import Cursor

def m0002_gadgets(c:Cursor) -> None:
  c.execute('CREATE TABLE gadgets (id INTEGER PRIMARY KEY)')
'''
  with migrations_pkg() as (pkg, d):
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.py', py)
    utest([{'level': 'info', '_': 'Checked migration files.', 'latest_version': 2}], check_records, pkg)


# check: report stored versions independently of the configured version and the number of migration files.
@utest_run
def _test_check_versions() -> None:
  for current in (0, 1, 2, 3):
    for configured in (None, 2, 4):
      with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
        config = make_group_config(root, user_version=configured)
        write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
        write_migration(d, 'm0002_a.sql', '-- First file in version 2.\n')
        write_migration(d, 'm0002_b.sql', '-- Second file in version 2.\n')
        with adjust_log_level('error'), Database.rw(config) as db:
          with db.conn:
            for name in config.names: db.conn.cursor().set_user_version(name, current)
        records = check_records(pkg, config)
        status = [r for r in records if r['_'] == 'Checked migrations.']
        utest_val([{'level': 'info', '_': 'Checked migrations.', 'current_version': current, 'latest_version': 2}], status)
        utest(False, any, (('count' in r for r in records)))
        mismatch = [r for r in records if 'configured_version' in r]
        utest_val([{'level': 'warn', '_': 'Latest migration version does not match the configured user_version.',
          'latest_version': 2, 'configured_version': 4}] if configured == 4 else [], mismatch)
        with adjust_log_level('error'), Database.ro(config) as db:
          utest_val([current, current], [db.conn.cursor().user_version(name) for name in config.names])
        with adjust_log_level('error'):
          utest([], table_names, config, _utest_label='check did not apply migrations')


# check: an empty package has latest version 0; attached database mismatches are still reported.
@utest_run
def _test_check_empty_and_attached_mismatch() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, _d):
    config = make_group_config(root)
    utest([{'level': 'info', '_': 'Checked migrations.', 'current_version': 0, 'latest_version': 0}], check_records, pkg,
      config)
    with Database.rw(config) as db:
      with db.conn: db.conn.cursor().set_user_version('aux', 1)
    records = check_records(pkg, config)
    utest(True, any, ((r['level'] == 'warn' and 'Attached user_version is out of sync' in str(r['_']) for r in records)))


# check: a configured but missing database fails without creating database files or reporting a current version.
@utest_run
def _test_check_missing_database() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, _d):
    config = DbConfig(names=('main',), data_dir=root, user_version=2)
    output = StringIO()
    with redirect_stdout(output):
      utest_exc(SystemExit, main_migrate, pkg, config=config, argv=['check'])
    utest('', output.getvalue)
    utest(False, os.path.exists, config.path('main'))


# check: a .py migration missing its stem-named function raises.
@utest_run
def _test_check_bad_py_raises() -> None:
  with migrations_pkg() as (pkg, d):
    write_migration(d, 'm0001_empty.py', 'x = 1\n')
    utest_migrate_error('must define a function named after the file stem', pkg, argv=['check'])


# run: applies pending migrations up to config.user_version.
@utest_run
def _test_run() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE main.widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', 'CREATE TABLE aux.gadgets (id INTEGER PRIMARY KEY);')
    with adjust_log_level('warn'):
      main_migrate(pkg, config=config, argv=['run'])
      utest(['widgets'], table_names, config, 'main', _utest_label='main table created')
      utest(['gadgets'], table_names, config, 'aux', _utest_label='aux table created')
      with Database.ro(config) as db:
        utest(2, db.conn.cursor().user_version, _utest_label='user_version advanced to 2')


# run -target: stops at the given version.
@utest_run
def _test_run_target() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', 'CREATE TABLE gadgets (id INTEGER PRIMARY KEY);')
    with adjust_log_level('error'): # Silences the expected files-beyond-target warning.
      main_migrate(pkg, config=config, argv=['run', '-target', '1'])
      utest(['widgets'], table_names, config, _utest_label='only version 1 applied')
      with Database.ro(config) as db:
        utest(1, db.conn.cursor().user_version, _utest_label='user_version stopped at 1')


# run -rerun: reapplies the latest batch without lowering or raising user_version.
@utest_run
def _test_run_rerun() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_seed.sql', 'INSERT INTO widgets DEFAULT VALUES;')
    with adjust_log_level('warn'):
      main_migrate(pkg, config=config, argv=['run'])
      with Database.ro(config) as db:
        utest_val(1, next(iter(db.conn.execute('SELECT count(*) FROM widgets')))[0], 'one row after run')
      main_migrate(pkg, config=config, argv=['run', '-rerun'])
      with Database.ro(config) as db:
        utest_val(2, next(iter(db.conn.execute('SELECT count(*) FROM widgets')))[0], 'rerun reapplied the latest batch')
        utest(2, db.conn.cursor().user_version, _utest_label='user_version unchanged by rerun')


# run -rerun: refuses when pending migrations exist or the target is not the latest version.
@utest_run
def _test_run_rerun_guards() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', 'CREATE TABLE gadgets (id INTEGER PRIMARY KEY);')
    with adjust_log_level('warn'):
      utest_migrate_error('does not match the latest migration version', pkg, config=config, argv=['run', '-rerun'])
    with adjust_log_level('error'): # Silences the expected files-beyond-target warning.
      main_migrate(pkg, config=config, argv=['run', '-target', '1'])
      utest_migrate_error('can only rerun the latest migration version', pkg, config=config,
        argv=['run', '-rerun', '-target', '1'])


def user_version(config:DbConfig) -> int:
  with Database.ro(config) as db: return db.conn.cursor().user_version()


# run: a migration that leaves a declared table that the schema parser cannot read is rolled back,
# along with the batches before it.
@utest_run
def _test_run_unreadable_declared_table_rolls_back() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', 'CREATE TABLE aux.gadgets (id INTEGER PRIMARY KEY, n INTEGER CHECK (n > 0));')
    schema = Schema('aux', structures=[
      Table('gadgets', columns=(Column('id', int, is_primary=True, is_unique=True), Column('n', int, is_opt=True)))])
    with adjust_log_level('silent'):
      utest_migrate_error("Table aux.gadgets has a stored definition that cannot be read: Column 'n': CHECK constraints",
        pkg, config=config, schemas=[schema], argv=['run'])
      utest_val([], table_names(config, 'main') + table_names(config, 'aux'), 'no tables created')
      utest(0, user_version, config, _utest_label='user_version unchanged')


# run and check: a declared table that was already unreadable blocks migration until a batch repairs it.
@utest_run
def _test_run_preexisting_unreadable_declared_table() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=1)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    schema = Schema('main', structures=[
      Table('legacy', columns=(Column('n', int, is_opt=True),)),
      Table('widgets', columns=(Column('id', int, is_primary=True, is_unique=True),))])
    with adjust_log_level('silent'):
      with Database.rw(config) as db: db.conn.execute('CREATE TABLE legacy (n INTEGER CHECK (n > 0))')
      utest_migrate_error('Table main.legacy has a stored definition that cannot be read',
        pkg, config=config, schemas=[schema], argv=['run'])
      utest(['legacy'], table_names, config, _utest_label='migration rolled back')
      utest(0, user_version, config, _utest_label='user_version unchanged')
      utest_migrate_error('Table main.legacy has a stored definition that cannot be read',
        pkg, config=config, schemas=[schema], argv=['check'])

      write_migration(d, 'm0001_repair_legacy.sql', 'DROP TABLE legacy; CREATE TABLE legacy (n INTEGER);')
      main_migrate(pkg, config=config, schemas=[schema], argv=['run'])
      utest(['legacy', 'widgets'], table_names, config, _utest_label='repairing batch applied')
      utest(1, user_version, config, _utest_label='user_version advanced')
      main_migrate(pkg, config=config, schemas=[schema], argv=['check'])


# run and check: an unreadable table that no schema declares is reported as a warning and does not block migration.
@utest_run
def _test_run_unreadable_undeclared_table_warns() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=1)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    schema = Schema('main', structures=[Table('widgets', columns=(Column('id', int, is_primary=True, is_unique=True),))])
    reason = "Table main.legacy has a stored definition that cannot be read: Column 'n': CHECK constraints are not supported."
    with adjust_log_level('silent'), Database.rw(config) as db:
      db.conn.execute('CREATE TABLE legacy (n INTEGER CHECK (n > 0))')
    for schemas in ([schema], None): # Without schemas no table is declared.
      for command in ('run', 'check'):
        records = migrate_records(pkg, config=config, schemas=schemas, argv=[command])
        warnings = [r['reason'] for r in records if r['level'] == 'warn' and 'reason' in r]
        utest_val([reason], warnings, f'{command} warnings; schemas={schemas}')
    utest(['legacy', 'widgets'], table_names, config, _utest_label='migration applied')
    utest(1, user_version, config, _utest_label='user_version advanced')


# run -trial: runs the migrations and checks, prints the remaining drift, and leaves the database unchanged.
@utest_run
def _test_run_trial() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=1)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY NOT NULL) STRICT;')
    schema = Schema('main', structures=[
      Table('widgets', is_strict=True, columns=(Column('id', int, is_primary=True, is_unique=True),)),
      Table('gadgets', is_strict=True, columns=(Column('id', int, is_primary=True, is_unique=True),))])
    output = StringIO()
    with adjust_log_level('silent'):
      with redirect_stdout(output):
        main_migrate(pkg, config=config, schemas=[schema], argv=['run', '-trial'])
      utest('CREATE TABLE main."gadgets" (\n  id INTEGER PRIMARY KEY NOT NULL\n) STRICT;\n', output.getvalue)
      utest([], table_names, config, _utest_label='trial rolled back')
      utest(0, user_version, config, _utest_label='user_version unchanged')

      write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY AUTOINCREMENT);')
      utest_migrate_error('AUTOINCREMENT is not supported', pkg, config=config, schemas=[schema], argv=['run', '-trial'])
      utest_migrate_error('mutually exclusive', pkg, config=config, argv=['run', '-trial', '-dry-run'])
      utest([], table_names, config, _utest_label='failed trial rolled back')


# run -rerun -trial: reapplies the latest batch and rolls back, so a batch that is not idempotent leaves no trace.
@utest_run
def _test_run_rerun_trial() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_seed.sql', 'INSERT INTO widgets DEFAULT VALUES;')
    with adjust_log_level('silent'): main_migrate(pkg, config=config, argv=['run'])
    records = migrate_records(pkg, config=config, argv=['run', '-rerun', '-trial'])
    utest_val(['Running versioned migrations.', 'Running migration m0002_seed.', 'Trial complete; all changes were rolled back.'],
      [r['_'] for r in records], 'the batch was reapplied')
    with Database.ro(config) as db:
      utest_val(1, next(iter(db.conn.execute('SELECT count(*) FROM widgets')))[0], 'rerun trial rolled back')
    utest(2, user_version, config, _utest_label='user_version unchanged')


# run: an unexpected exception in the drift check is logged and does not roll back the migration.
@utest_run
def _test_run_drift_check_failure_does_not_roll_back() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=1)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY NOT NULL) STRICT;')
    schema = Schema('main', structures=[
      Table('widgets', is_strict=True, columns=(Column('id', int, is_primary=True, is_unique=True),))])
    with patch('pithy.sqlite.migrate.versions.gen_migration', side_effect=RuntimeError('generator bug')):
      records = migrate_records(pkg, config=config, schemas=[schema], argv=['run'])
    utest_val(['The drift check failed unexpectedly; the migration itself is not affected.'],
      [r['_'] for r in records if r['level'] == 'error'])
    utest(['widgets'], table_names, config, _utest_label='migration applied')
    utest(1, user_version, config, _utest_label='user_version advanced')


# sync: automigrates the database to the declared schemas and stamps user_version to the latest migration version.
@utest_run
def _test_sync() -> None:
  schema = Schema('main', structures=[
    Table('widgets', columns=(
      Column('id', int, is_primary=True, is_unique=True),
      Column('name', str),
    )),
  ])
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    write_migration(d, 'm0001_a.sql', '-- placeholder; sync does not run migration files.\n')
    write_migration(d, 'm0002_b.sql', '-- placeholder; sync does not run migration files.\n')
    with adjust_log_level('warn'):
      main_migrate(pkg, config=config, schemas=[schema], argv=['sync'])
      utest(['widgets'], table_names, config, _utest_label='sync created the table')
      with Database.ro(config) as db:
        c = db.conn.cursor()
        utest(2, c.user_version, 'main', _utest_label='main stamped to latest migration version')
        utest(2, c.user_version, 'aux', _utest_label='aux stamped to latest migration version')


# sync: with no migration files, bootstraps the schemas at version 0.
@utest_run
def _test_sync_bootstrap() -> None:
  schema = Schema('main', structures=[Table('t', columns=(Column('id', int, is_primary=True, is_unique=True),))])
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    with adjust_log_level('warn'):
      main_migrate(pkg, config=config, schemas=[schema], argv=['sync'])
      utest(['t'], table_names, config, _utest_label='sync created the table')
      with Database.ro(config) as db:
        utest(0, db.conn.cursor().user_version, _utest_label='user_version stays 0 with no migration files')


# sync: checks that tables are readable before commit; an undeclared unreadable table is reported as a warning.
@utest_run
def _test_sync_checks_tables_readable() -> None:
  schema = Schema('main', structures=[Table('t', columns=(Column('id', int, is_primary=True, is_unique=True),))])
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    write_migration(d, 'm0001_a.sql', '-- placeholder; sync does not run migration files.\n')
    with adjust_log_level('silent'), Database.rw(config) as db:
      db.conn.execute('CREATE TABLE legacy (n INTEGER CHECK (n > 0))')

    # A declared table that is unreadable after the statements are applied fails the sync, which rolls back.
    unreadable = {('main', 't'): 'Table main.t has a stored definition that cannot be read: simulated.'}
    with patch('pithy.sqlite.migrate.versions.find_unreadable_tables', return_value=unreadable), adjust_log_level('silent'):
      utest_migrate_error('Table main.t has a stored definition that cannot be read: simulated.',
        pkg, config=config, schemas=[schema], argv=['sync'])
    utest(['legacy'], table_names, config, _utest_label='failed sync rolled back')
    utest(0, user_version, config, _utest_label='user_version unchanged')

    records = migrate_records(pkg, config=config, schemas=[schema], argv=['sync'])
    utest_val(["Table main.legacy has a stored definition that cannot be read: Column 'n': CHECK constraints are not supported."],
      [r['reason'] for r in records if r['level'] == 'warn' and 'reason' in r], 'undeclared table warning')
    utest(['legacy', 't'], table_names, config, _utest_label='sync created the table')
    utest(1, user_version, config, _utest_label='user_version stamped')


# sync: without schemas raises.
@utest_run
def _test_sync_without_schemas_raises() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    with adjust_log_level('warn'):
      utest_migrate_error('The sync command requires schemas', pkg, config=config, argv=['sync'])


# undeclared: lists the objects that the schemas do not declare, without modifying the database.
@utest_run
def _test_undeclared() -> None:
  schema = Schema('main', structures=[Table('t', columns=(Column('id', int, is_opt=True),))])
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    with Database.rw(config) as db, db.conn:
      db.conn.execute('CREATE TABLE t (id INTEGER)')
      db.conn.execute('CREATE TABLE removed (id INTEGER)')
      db.conn.execute('CREATE INDEX removed_idx ON removed (id)')
      db.conn.execute('CREATE TABLE aux.other (id INTEGER)')
    output = StringIO()
    with redirect_stdout(output), adjust_log_level('warn'):
      main_migrate(pkg, config=config, schemas=[schema, Schema('aux')], argv=['undeclared'])
    utest(['table main.removed', 'index main.removed_idx on removed', 'table aux.other'], output.getvalue().splitlines)
    utest(['removed', 't'], table_names, config, _utest_label='undeclared does not modify the database')
    with adjust_log_level('warn'):
      utest_migrate_error('The undeclared command requires schemas', pkg, config=config, argv=['undeclared'])


# gen: diffs the live database against the schemas; the database must be at the latest migration version.
@utest_run
def _test_gen() -> None:
  widgets = Table('widgets', columns=(
    Column('id', int, is_primary=True, is_unique=True),
    Column('name', str),
  ))
  gadgets = Table('gadgets', columns=(Column('id', int, is_primary=True, is_unique=True),))
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    with adjust_log_level('warn'):
      # First generation: the database is empty at version 0 with no migration files; the diff is the initial widgets table.
      main_migrate(pkg, config=config, schemas=[Schema('main', structures=[widgets])], argv=['gen', 'initial'])
      path1 = os.path.join(d, 'm0001_initial.sql')
      utest(True, os.path.exists, path1, _utest_label='m0001 generated')
      utest([], table_names, config, _utest_label='gen does not modify the database')
      # The draft m0001 is now pending: the database is behind the latest migration version, so gen refuses.
      utest_migrate_error('is behind the latest migration version', pkg, config=config,
        schemas=[Schema('main', structures=[widgets, gadgets])], argv=['gen', 'add_gadgets'])
      # After running the pending migration, gen diffs incrementally: only the new gadgets table.
      main_migrate(pkg, config=config, schemas=[Schema('main', structures=[widgets])], argv=['run', '-target', '1'])
      main_migrate(pkg, config=config, schemas=[Schema('main', structures=[widgets, gadgets])], argv=['gen', 'add_gadgets'])
      path2 = os.path.join(d, 'm0002_add_gadgets.sql')
      utest(True, os.path.exists, path2, _utest_label='m0002 generated')
      with open(path2) as f:
        content = f.read()
      utest_val(True, 'gadgets' in content, 'diff contains the new table')
      utest_val(False, 'widgets' in content, 'diff excludes the already-migrated table')


# gen: a database ahead of the migration files raises.
@utest_run
def _test_gen_db_ahead_raises() -> None:
  schema = Schema('main', structures=[Table('t', columns=(Column('id', int, is_primary=True, is_unique=True),))])
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    with adjust_log_level('warn'):
      with Database.rw(config) as db:
        with db.conn:
          c = db.conn.cursor()
          for name in config.names: c.set_user_version(name, 3)
      utest_migrate_error('is ahead of the latest migration version', pkg, config=config, schemas=[schema], argv=['gen'])


# Generation errors are reported as an error message that includes the exception notes, not as a traceback.
@utest_run
def _test_gen_error_is_reported() -> None:
  schema = Schema('main', structures=[Table('t', columns=(Column('c', int, is_opt=True),))])
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root)
    with Database.rw(config) as db, db.conn:
      db.conn.execute('CREATE TABLE t (a INTEGER, b INTEGER)')
    with adjust_log_level('warn'):
      utest_migrate_error('Confusing column changes for table', pkg, config=config, schemas=[schema], argv=['gen'])
      utest_migrate_error('Failed to generate migration for table main."t".', pkg, config=config, schemas=[schema],
        argv=['gen'])
      utest_migrate_error("Schema 'missing' does not exist", pkg, config=config, schemas=[Schema('missing')],
        argv=['undeclared'])


def add_aux_config(root:str, *, user_version:int) -> DbConfig:
  'Initialize a group of only main at version 1 under root, and return a config that adds aux.'
  data_dir = os.path.join(root, 'data')
  make_dirs(data_dir)
  main_only = DbConfig(names=('main',), data_dir=data_dir)
  with adjust_log_level('silent'):
    Database.initialize(main_only)
    with Database.rw(main_only) as db, db.conn:
      db.conn.execute('CREATE TABLE widgets (id INTEGER PRIMARY KEY)')
      db.conn.cursor().set_user_version('main', 1)
  return DbConfig(names=('main', 'aux'), data_dir=data_dir, user_version=user_version)


def manifest_names(config:DbConfig) -> list[str]:
  return list(DbConfig.load_manifest(config.data_dir).names)


aux_gadgets_sql = 'CREATE TABLE aux.gadgets (id INTEGER PRIMARY KEY);'


# run: a database that the manifest does not list is created with the permissions of main, migrated,
# and then added to the manifest.
@utest_run
def _test_run_new_database() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = add_aux_config(root, user_version=2)
    os.chmod(config.path('main'), 0o640)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', aux_gadgets_sql)
    with adjust_log_level('silent'):
      main_migrate(pkg, config=config, argv=['run'])
      utest(['gadgets'], table_names, config, 'aux', _utest_label='aux migrated')
      with Database.ro(config) as db:
        utest_val([2, 2], [db.conn.cursor().user_version(name) for name in config.names], 'group versions')
    utest(0o640, lambda: os.stat(config.path('aux')).st_mode & 0o777, _utest_label='aux mode matches main')
    utest(['main', 'aux'], manifest_names, config)


# run: a missing file that the manifest lists is lost; nothing is created.
@utest_run
def _test_run_lost_database() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = make_group_config(root, user_version=1)
    write_migration(d, 'm0001_gadgets.sql', aux_gadgets_sql)
    os.remove(config.path('aux'))
    with adjust_log_level('silent'):
      utest_migrate_error("(db: 'aux'); the manifest lists it, so the file is lost", pkg, config=config, argv=['run'])
    utest(False, os.path.exists, config.path('aux'))


# run: without a manifest a missing file cannot be classified; nothing is created and the error points to init.
@utest_run
def _test_run_missing_manifest() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = add_aux_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', aux_gadgets_sql)
    os.remove(config.manifest_path)
    with adjust_log_level('silent'):
      utest_migrate_error('python3 -m pithy.sqlite.database init APP', pkg, config=config, argv=['run'])
    utest(False, os.path.exists, config.path('aux'))
    utest(False, os.path.exists, config.manifest_path)


# run: if any missing file is lost, no new database is created either.
@utest_run
def _test_run_new_and_lost_databases() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    group = make_group_config(root, user_version=1)
    config = DbConfig(names=('main', 'aux', 'extra'), data_dir=group.data_dir, user_version=1)
    write_migration(d, 'm0001_tables.sql', aux_gadgets_sql + '\nCREATE TABLE extra.things (id INTEGER PRIMARY KEY);')
    os.remove(config.path('aux'))
    with adjust_log_level('silent'):
      utest_migrate_error("(db: 'aux'); the manifest lists it", pkg, config=config, argv=['run'])
    utest(False, os.path.exists, config.path('extra'))
    utest(['main', 'aux'], manifest_names, config)


# run -dry-run and -trial: an empty stand-in replaces the new database, and the data dir is left unchanged.
@utest_run
def _test_run_new_database_dry_run_and_trial() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = add_aux_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    gadgets_sql = 'CREATE TABLE aux.gadgets (id INTEGER PRIMARY KEY NOT NULL) STRICT;'
    write_migration(d, 'm0002_gadgets.sql', gadgets_sql)
    schemas = [Schema('aux', structures=[
      Table('gadgets', is_strict=True, columns=(Column('id', int, is_primary=True, is_unique=True),))])]
    listing = sorted(os.listdir(config.data_dir))
    for flag, exp_output in (('-dry-run', f'-- dry run: m0002_gadgets.sql\n{gadgets_sql}\n'), ('-trial', '')):
      output = StringIO()
      with redirect_stdout(output), adjust_log_level('silent'):
        main_migrate(pkg, config=config, schemas=schemas, argv=['run', flag])
      utest(exp_output, output.getvalue, _utest_label=f'{flag}: output')
      utest(listing, lambda: sorted(os.listdir(config.data_dir)), _utest_label=f'{flag}: data dir unchanged')
      utest(['main'], manifest_names, config, _utest_label=f'{flag}: manifest unchanged')
    records = migrate_records(pkg, config=config, schemas=schemas, argv=['run', '-trial'])
    utest_val([{'level': 'info', '_': 'New database would be created.', 'name': 'aux', 'path': config.path('aux')}],
      [r for r in records if r['_'] == 'New database would be created.'])


# run: a failed migration leaves the new file without listing it in the manifest; a retry succeeds and lists it.
@utest_run
def _test_run_new_database_retry() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = add_aux_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    write_migration(d, 'm0002_gadgets.sql', aux_gadgets_sql + '\nSELECT bad_fn();')
    with adjust_log_level('silent'):
      utest_exc(Exception, main_migrate, pkg, config=config, argv=['run'])
      utest(True, os.path.exists, config.path('aux'))
      utest(['main'], manifest_names, config, _utest_label='manifest not updated after failure')
      write_migration(d, 'm0002_gadgets.sql', aux_gadgets_sql)
      main_migrate(pkg, config=config, argv=['run'])
      utest(['gadgets'], table_names, config, 'aux', _utest_label='retry migrated aux')
      utest(2, user_version, config)
    utest(['main', 'aux'], manifest_names, config)


# run: a new database requires a pending migration, and cannot be created by a rerun.
@utest_run
def _test_run_new_database_without_pending() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = add_aux_config(root, user_version=1)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    with adjust_log_level('silent'):
      utest_migrate_error('New databases require a pending migration to populate them: aux', pkg, config=config, argv=['run'])
      utest_migrate_error('rerun cannot create new databases: aux', pkg, config=config, argv=['run', '-rerun'])
    utest(False, os.path.exists, config.path('aux'))


# gen: a new database is diffed against an empty stand-in without creating its file.
@utest_run
def _test_gen_new_database() -> None:
  with tempfile.TemporaryDirectory() as root, migrations_pkg() as (pkg, d):
    config = add_aux_config(root, user_version=2)
    write_migration(d, 'm0001_widgets.sql', 'CREATE TABLE widgets (id INTEGER PRIMARY KEY);')
    schemas = [Schema('aux', structures=[Table('gadgets', columns=(Column('id', int, is_primary=True, is_unique=True),))])]
    with adjust_log_level('silent'):
      main_migrate(pkg, config=config, schemas=schemas, argv=['gen', 'gadgets'])
    with open(os.path.join(d, 'm0002_gadgets.sql')) as f:
      utest_val(True, 'CREATE TABLE aux."gadgets"' in f.read(), 'gen created the aux table')
    utest(False, os.path.exists, config.path('aux'))
    utest(['main'], manifest_names, config)
