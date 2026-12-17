# pithy.sqlite.migrate

This module supports versioned schema migrations for `pithy.sqlite` database groups.
It provides a CLI implementation for running migrations in transactions,
and a migration generator that diffs the current database against the schemas declared in application code.

The design assumes that developers will author and test migrations against recent backups with representative data.
It does not require or enforce that a database can be rebuilt from the full migration history.

Old migrations that are no longer necessary and present maintenance problems may be pruned.
This bounds the "code rot" problem for migrations that call application code:
only migrations in the recent window between the oldest restorable backup and HEAD must be retained.

The developer is responsible for database state: the workflow starts from a current/restored copy,
and recovery from a bad migration is another restore. The tool checks that the database matches the checked-in
migration history at each step, so accidental departures from the workflow are caught early.

## Project setup

1. Create a migrations package inside the application, e.g. `myapp/migrations/__init__.py`.
   It must be a regular package (a single directory). Its `.py` migrations are imported as submodules,
   so they can use relative and absolute imports to reach application code (validators, converters, etc.).

2. Declare the database group as a `DbConfig`, including `user_version`: the schema version the application code expects.

3. Declare the schemas as `pithy.sqlite.schema.Schema` structures.

4. Add a migration script to the project that calls `main_migrate`:

```python
from myapp import config, schemas
from myapp import migrations
from pithy.sqlite.migrate.main import main_migrate

if __name__ == '__main__': main_migrate(migrations, config=config, schemas=schemas)
```

The script must run in the application's environment, because `.py` migrations can import application code.

## Migration files

* Files are named `m<number>_<description>.py|sql`, e.g. `m0007_add_events.sql`. The description suffix is required.
* Multiple files may share a version number; they form a batch that runs together, ordered by name.
* Versions must be contiguous with no gaps. The floor need not be 1: old migrations may be pruned
  once no restorable backup predates them.
* A `.sql` file is executed as a script.
* A `.py` file must define a function named after its file stem, e.g. `def m0007_backfill(c:Cursor) -> None`.
  The stem-named function makes the migration identifiable in stack traces.
* All pending batches run in a single transaction with foreign keys disabled and a `foreign_key_check` before commit;
  any failure rolls the entire run back. `user_version` advances across every database in the group as each batch completes.

## Commands

* `check`: validate file naming, version contiguity, and that each `.py` migration imports cleanly and defines its stem-named function.
  With an explicit config, open the database group read-only and report `current_version` (the stored `main.user_version`) alongside `latest_version` (the highest migration file version, or 0 when there are no files).
  The configured `user_version` is the application's expected version; it is not used as the current database version.
  Existing warnings report attached database version mismatches and differences from the configured version.
  Missing or unreadable databases fail the check; they are not created or reported as version 0.
  The check also fails if the schema parser cannot read the stored definition of a declared table; see "Readable tables".
  Without config, only validate the files and report `latest_version`.
* `run [-target N] [-rerun] [-dry-run] [-trial]`: run all pending versioned migrations; the target defaults to `config.user_version`.
  Before commit, the stored definition of every table is checked; see "Readable tables".
  If the schema parser cannot read a declared table at that point, the run fails and rolls back.
  When migrating to the latest version, the database is also diffed against the declared schemas before commit.
  Any remaining drift is reported as a warning: the migration files should produce exactly the declared schemas.
  The drift check is advisory; a failure of the check itself is logged and never rolls back the run.
  `-rerun` instead reapplies the latest batch even though the stored `user_version` already covers it;
  this is a shortcut around the restore-and-run cycle for iterating on edits to the current migration.
  A failed rerun rolls back, but a successful reapply of a non-idempotent batch will corrupt the database.
  `-trial` runs the pending batches and all of the checks, prints the statements of any remaining drift, and then rolls back.
  Use it to iterate on a migration without a restore between attempts.
  Effects that a `.py` migration has outside the database are not undone.
  `-rerun -trial` rehearses a rerun: it reapplies the latest batch, runs the checks and rolls back,
  so a batch that is not idempotent cannot corrupt the database.
  The result describes the batch applied on top of its own earlier result, so it is only meaningful for an idempotent batch.
  A database that is new to the group is created before the migrations run; see "Adding a database".
* `gen [description]`: generate the next numbered migration file by diffing the database against the declared schemas.
  Refuses unless the database `user_version` equals the latest migration file version; see the workflow below.
  A new database is diffed against an empty stand-in, so its file is not created.
* `sync [-dry-run]`: diff the live database against the declared schemas, apply the difference, and update
  `user_version` across the group to the latest migration file version, in a single transaction.
  Sync does not run any migration files. It is useful for reconciling a drifted database or adopting an existing one.
  Before commit, the stored definition of every table is checked, as `run` does; see "Readable tables".
* `undeclared`: list the objects in the database that the declared schemas do not account for, one per line,
  as `<type> <schema>.<name>`; an index or trigger also names its table.
  The other commands never drop a table that was removed from a schema, so such tables remain until a migration drops them.
  This command finds them. It only reads the database, and it omits SQLite internal objects and the shadow tables of virtual tables.

Expected errors, such as a version mismatch or a schema that cannot be diffed, are reported as an `error:` message
with a nonzero exit status and no traceback. Any other exception propagates with its traceback.

## Development workflow

The dev database is kept in a known state: restored from a backup of production, and therefore matching the
checked-in migration history. `run -trial` iterates without changing it; once a migration is committed, the way back is a restore.

1. Restore the dev database from production (or the cached local copy of it). It is now at version N,
   with migrations m1..mN applied. If teammate migrations are pending after a pull, run `run` first.
2. Edit the schema declarations in application code.
3. Run `gen <description>`: it diffs the database against the declared schemas and writes `m<N+1>_<description>.sql`.
4. Review (and edit if needed) the generated file. Bump the application's declared `user_version` to N+1.
5. Run `run -trial` until the migration passes its checks and reports no drift. A trial leaves the database unchanged,
   so the file can be edited, or deleted and regenerated, between attempts without a restore.
6. Run `run` and inspect the results.
7. If the committed results show that the migration is wrong: restore again and return to step 5.
   If the batch is idempotent, `run -rerun` reapplies it without a restore; rehearse it first with `run -rerun -trial`.
8. Commit the migration file together with the schema and `user_version` changes.

`gen` refuses to run unless the database `user_version` equals the latest migration file version.
This catches the common mistakes: forgetting to restore, generating on top of an unapplied draft
(which would stack a second pending version), and running against a database left by another branch.
The intended state is always version N (clean) or N+1 (one draft migration in progress).

### Readable tables

The generator diffs a table by parsing its definition as stored in `sqlite_schema`.
The parser supports only a subset of SQLite syntax, aimed at the definitions that `gen` produces.
For example, it rejects CHECK constraints, foreign keys, AUTOINCREMENT, COLLATE and non-strict type names.
A table that the parser cannot read is called unreadable.
While a declared table is unreadable, `gen` fails and the drift check cannot be completed.

`run` therefore checks every table in the group before commit, after the pending batches have run.
The run fails if a table that the schemas declare is unreadable at that point.
The error names the table and the unsupported syntax, and the whole run rolls back.
`check` applies the same rule to the database as it stands, and `sync` applies it before commit.

It does not matter whether the run made the table unreadable or it was unreadable beforehand.
No further migration is applied until the table is readable.
To repair it, add a migration that rebuilds the table in the form that `gen` produces, or extend the parser first.
A run whose batches repair the table passes, because only the state after the batches is checked.

An unreadable table that no schema declares is reported as a warning, because the generator never reads it.
The `undeclared` command lists such tables so that a migration can drop them.
If the migration script provides no schemas then no table is declared, and every unreadable table is a warning.
Virtual tables, their shadow tables and SQLite internal tables are not checked.

Indexes are compared as text and are not parsed. A hand-written index in a different form appears as drift.

### Descriptions

The `desc` text of a schema, table, column or index is documentation for the Python declarations and for standalone schema files.
Generated migrations omit it, so they do not write descriptions to the database.
Comments stored by earlier migrations remain until the table is rebuilt.
SQLite would store comments written inside a table definition, but ALTER TABLE cannot update them, so they would become stale.
A change that only edits descriptions needs no migration and no version bump.

### Adding a database

A group is declared by `DbConfig.names`, and every configured file must exist to open it.
To add a database, add its name to the config, declare its schema, and run `gen` and `run` as usual.
`run` creates the new file, because a migration cannot.

The data dir holds a manifest (`_db_manifest.json`) that records the group as it last existed.
`run` uses it to classify each configured database whose file is missing:
* The manifest does not list the name: the database is new. It is created in WAL mode, migrated, and added to the manifest.
* The manifest lists the name: the file is lost or the data dir is wrong. The run fails.
* There is no manifest: the run fails. For a new group, or a group that predates manifests,
  run `python3 -m pithy.sqlite.database init APP` to create the missing files and write the manifest.

`main` is always listed, so a missing `main` is always an error.
A restore lists only the databases whose files exist, so a backup that predates a new database can be migrated.
If any missing file is an error, no file is created.
A lost file is therefore never replaced by an empty one.

A new database requires a pending migration; otherwise it would remain empty. It cannot be created by `-rerun`.
The new file starts with the `user_version` of `main`, so the group stays in sync.
Its permission bits are copied from `main.db`; its owner is the user that runs the migration.
Its group follows the OS rules for a new file: on Linux the process group, unless the data dir is setgid.
A deploy that runs migrations as a different user than the application must fix the ownership afterwards.

The manifest is updated only after a successful run, and only its names change;
other differences from the config are left for the `manifest` check to report.
If the migration fails, the new file remains, but the manifest does not list it.
A retry therefore treats the file as part of the group, and the manifest is updated when the run succeeds.

`-dry-run` and `-trial` create no files and do not write the manifest.
They report each database that would be created, and attach an empty temporary database in its place,
so a trial runs the new migration and all of its checks.

`check`, `sync` and `undeclared` do not create databases; they fail while a configured file is missing.

### Data migrations

For migrations that transform existing data, especially semantic fixes written in Python:

1. Author the batch for version N+1: the generated `.sql` for structural changes,
   plus hand-written `.py` files for the data transformations, sharing the same version number.
2. Run `run -trial` until the batch passes its checks. A trial rolls back, so it cannot be used to inspect the transformed data.
3. Run `run` and inspect the results.
4. To iterate: restore (back to version N) and run again; or, if the batch is idempotent, `run -rerun` skips the restore.

## Deployment

Run `run` during deploy. The target defaults to the application's declared `user_version`.
A database newly added to the group is created; a lost database file fails the deploy. See "Adding a database".
A deploy that spans multiple versions replays each pending checked-in step in order;
intermediate schemas are never recomputed, because each step's diff was generated at development time.
Everything runs in one transaction, so a failed deploy leaves the database untouched.
The run fails if the schema parser cannot read a declared table after the migrations; see "Readable tables".
The drift check warns if the migrated database does not match the declared schemas.

`sync` is deliberately not part of the deploy path. For a database with unexpected drift
(a manual change, or an existing database being ported to this system), reconcile explicitly:
`sync` moves it to the declared schemas and stamps it to the current version.
