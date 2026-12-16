# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'''
Reusable CLI entry point for project migration commands.

A project defines its own migration script that calls `main_migrate` with its migrations package, config and schemas:

  from myapp import config, schemas
  from myapp import migrations
  from pithy.sqlite.migrate.main import main_migrate

  if __name__ == '__main__': main_migrate(migrations, config=config, schemas=schemas)

The script must run in the application's environment because .py migrations import application code.
'''


_context_keywords_ = ['cli', 'command line', 'database', 'dry run', 'migration generation', 'schema drift', 'schema sync',
  'user_version', 'versioned migrations']

import types
from argparse import Namespace
from typing import Iterable, Sequence

from ...argparser import CommandParser
from ...logs import logI, logW
from ..database import Database, DbConfig
from ..schema import Schema
from .gen import find_undeclared
from .transaction import MigrationError
from .versions import (check_migrations, check_tables_readable, find_new_databases, generate_migration_file, migrate_database,
  open_with_stand_ins, sync_database)


def main_migrate(migrations:types.ModuleType|str, *, config:DbConfig|None=None, schemas:Iterable[Schema]|None=None,
 argv:Sequence[str]|None=None) -> None:
  '''
  Parse a migration command verb from argv (defaulting to sys.argv) and execute it.

  Commands:
  * check: validate the migrations package and report the stored and latest migration versions when config is provided.
    With config, it also fails if the database contains declared tables that the schema parser cannot read.
  * run: run all pending versioned migrations up to the target version, then check the result against the schemas.
    The -rerun flag instead reapplies the latest (presumably idempotent) batch, for quick iteration on its files.
    The -trial flag runs the migrations and checks, then rolls back.
    A configured database that is new to the group is created first; see `migrate_database`.
  * gen: generate the next versioned migration file by diffing the database against the schemas.
    A new database is diffed against an empty stand-in, without creating its file.
  * sync: automigrate the database to the current schemas and update `user_version` to the latest migration version;
    use it to reconcile a drifted database without a formal migration.
  * undeclared: list the objects in the database that the schemas do not declare, such as tables removed from a schema.

  config defaults to `Database.global_config()` for run, gen, sync, and undeclared;
  check without config only validates files. With config, it opens the database read-only to report its stored version;
  config.user_version is the application's expected version, not the database's current version.

  A `MigrationError` raised by a command is reported as an error message without a traceback and a nonzero exit status.
  Any other exception propagates with its traceback.
  '''

  def get_config() -> DbConfig:
    return config or Database.global_config()

  def main_check(args:Namespace) -> None:
    'Validate migration files and, with config, report the current database version alongside the latest migration version.'
    files = check_migrations(migrations)
    latest = max((f.version for f in files), default=0)
    if config is None:
      logI('Checked migration files.', latest_version=latest)
      return
    with Database.ro(config) as db:
      c = db.conn.cursor()
      current = c.user_version()
      logI('Checked migrations.', current_version=current, latest_version=latest)
      if config.user_version is not None and config.user_version != latest:
        logW('Latest migration version does not match the configured user_version.', latest_version=latest,
          configured_version=config.user_version)
      check_tables_readable(c, config.names, schemas)

  def main_run(args:Namespace) -> None:
    'Run all pending versioned migrations, then check the result against the schemas (if provided).'
    migrate_database(migrations, config=get_config(), target_version=args.target, schemas=schemas, rerun=args.rerun,
      dry_run=args.dry_run, trial=args.trial)

  def main_gen(args:Namespace) -> None:
    'Generate the next versioned migration file by diffing the database against the current schemas.'
    # The database must be at the latest checked-in migration version, typically a freshly restored copy of production;
    # see generate_migration_file. The database itself is not modified.
    if schemas is None:
      raise MigrationError('The gen command requires schemas, but none were provided to main_migrate.')
    # A new database is diffed against an empty stand-in, so its file is not created; see `find_new_databases`.
    cfg = get_config()
    with cfg.shared_lock():
      new_names = find_new_databases(cfg)
      if new_names: logI('Diffing new databases against empty stand-ins.', names=new_names)
      with open_with_stand_ins(cfg, new_names, rw=False) as db:
        generate_migration_file(db.conn, migrations, schemas, description=args.description,
          declared_user_version=cfg.user_version)

  def main_sync(args:Namespace) -> None:
    'Automigrate the database to the current schemas and update user_version to the latest migration version.'
    if schemas is None:
      raise MigrationError('The sync command requires schemas, but none were provided to main_migrate.')
    sync_database(migrations, config=get_config(), schemas=schemas, dry_run=args.dry_run)

  def main_undeclared(args:Namespace) -> None:
    'List the objects in the database that the schemas do not declare; the database is not modified.'
    if schemas is None:
      raise MigrationError('The undeclared command requires schemas, but none were provided to main_migrate.')
    count = 0
    with Database.ro(get_config()) as db:
      for schema in schemas:
        for type_, name, table in find_undeclared(conn=db.conn, schema=schema):
          on_table = '' if table == name else f' on {table}'
          print(f'{type_} {schema.name}.{name}{on_table}')
          count += 1
    logI('Listed undeclared names.', count=count)

  parser = CommandParser(prog='migrate', description='Database migration tool.')

  parser.add_command(main_check)

  command_run = parser.add_command(main_run)
  command_run.add_argument('-target', type=int, default=None, help='Target version; defaults to config.user_version.')
  command_run.add_argument('-rerun', action='store_true',
    help='Reapply the latest (presumably idempotent) batch without a restore; a shortcut for iterating on its files.')
  command_run.add_argument('-dry-run', action='store_true',
    help='Print pending migrations and the new databases that would be created, without applying or creating them.')
  command_run.add_argument('-trial', action='store_true',
    help='Run pending migrations and all checks, print any remaining drift, then roll back. '
      'Effects outside the database are not undone.')

  command_gen = parser.add_command(main_gen)
  command_gen.add_argument('description', nargs='?', default='',
    help="Description suffix for the generated file name; defaults to 'migration'.")

  command_sync = parser.add_command(main_sync)
  command_sync.add_argument('-dry-run', action='store_true', help='Print sync statements without applying them.')

  parser.add_command(main_undeclared)

  try: parser.parse_and_run_command(argv)
  except MigrationError as e:
    # These are expected problems with the user's setup, files or database state, so the traceback is not useful.
    # Other exceptions propagate: they indicate a bug or a failure inside a migration file, where the traceback is needed.
    exit('\n'.join((f'error: {e}', *getattr(e, '__notes__', ()))))
