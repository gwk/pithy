# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from datetime import date as Date, datetime as DateTime, time as Time

from pithy.io import outL, outM
from pithy.sqlite.parse import Source, sql_parser
from pithy.sqlite.schema import Column, Index, Schema, Table
from pithy.transtruct import TranstructorInputError


s1 = Schema('s1',
  desc='s1 test schema.',
  structures=[

    Table('KeyVal',
      is_strict=True,
      without_rowid=True,
      columns=(
        Column(name='key', allow_kw=True, datatype=str, is_primary=True, is_unique=True, desc='The string key.'),
        Column(name='val', datatype=object, is_opt=True, desc='The value, whose type is treated as dynamic.'),
    )),

    Table('Privilege',
      desc='A user privilege.',
      is_strict=True,
      columns=(
        Column(name='id', datatype=int, is_primary=True, is_unique=True),
        Column(name='name', datatype=str, is_unique=True),
        Column(name='description', datatype=str, default=''),

        Column(name='name_lower', datatype=str, virtual='lower(name)'), # Test function call.
    )),

    Table('User',
      is_strict=True,
      columns=(
        Column(name='id', datatype=int, is_primary=True, is_unique=True),
        Column(name='email', datatype=str, is_unique=True),
        Column(name='name', datatype=str, is_unique=True),
        Column(name='is_active', datatype=bool),
        Column(name='role', datatype=str),
    )),

    Index('User__email', table='User', columns=('email',)),
    Index('User__role__email', table='User', columns=('role', 'email')),
    Index('User__email__active', table='User', columns=('email',), where='is_active'),

    Table('UserPrivilege',
      is_strict=True,
      without_rowid=True,
      primary_key=('uid', 'privilege_id'),
      columns=(
        Column(name='uid', datatype=int),
        Column(name='privilege_id', datatype=int),
    )),

    Table('UserPrivilegeDelta',
      is_strict=True,
      columns=(
        Column(name='id', datatype=int, is_primary=True, is_unique=True),
        Column(name='up_id', datatype=int),
        Column(name='changed_by', datatype=int, desc='The user who made the change.'),
        Column(name='changed_at', datatype=DateTime, default="(CURRENT_TIMESTAMP||'Z')",
          desc='The time the change was made in UTC.'),
        Column(name='kind', datatype=str, desc='The kind of change: "I" (insert) | "U" (update) | "D" (delete).'),
        Column(name='changes', datatype=dict, desc='The changed items.'),
        Column(name='previous', datatype=dict, desc='The previous items.'),
    )),

    Table('Event',
     is_strict=True,
      columns=(
        Column(name='id', datatype=int, is_primary=True, is_unique=True),
        Column(name='title', datatype=str),
        Column(name='date', datatype=Date, desc='The event date.'),
        Column(name='start_time', datatype=Time, desc='The event start time.'),
        Column(name='end_time', datatype=Time, desc='The event end time.'),
        Column(name='metadata', datatype=dict, is_opt=True, desc='Additional event metadata.'),
    )),
  ]
)


def test_schema_parse(table:Table) -> None:

  sql = table.sql(comments=True)
  sql_lines = sql.split('\n')
  source = Source(name=table.name, text=sql)
  ast = sql_parser.parse('create_stmt', source)

  try:
    parsed_table = Table.parse(table.name, sql)
  except TranstructorInputError as e:
    print('\nSQL:', *[f'{n:02}| {line}' for n, line in enumerate(sql_lines, 1)], sep='\n')
    outM('\nAST', ast, color=True)
    raise e

  if hints := table.diff_hints(parsed_table):
    hints_str = ', '.join(hints)
    outL(f'\nParsed table does not match original table: {hints_str}.')
    outM('\nOriginal', table)
    outM('\nParsed', parsed_table)

    for pc, oc in zip(parsed_table.columns, table.columns):
      if pc.name != oc.name: break
      if pc != oc:
        outM('Orig   Column', oc, color=True)
        outM('Parsed Column', pc, color=True)


for i, table in enumerate(s1.tables):
  test_schema_parse(table)
