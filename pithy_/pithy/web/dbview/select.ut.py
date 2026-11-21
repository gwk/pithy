# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from pithy.sqlite.schema import Column, Schema, Table
from pithy.web.dbview import DbView
from utest import utest


def table(name:str) -> Table: return Table(name, columns=(Column('id', int),))


def view(*schemas:Schema) -> DbView: return DbView(schemas, vis={})


main_schema = Schema('', structures=[table('users'), table('some table')])
aux_schema = Schema('aux', structures=[table('logs'), table('users')])

multi_view = view(main_schema, aux_schema)
main_view = view(main_schema)
aux_view = view(aux_schema)


def button_text(v:DbView, table_name:str) -> str:
  'The static text of the button; the browser inserts the selected option text at the empty selectedcontent element.'
  return v.table_select(table_name).pick('button').text


def options(v:DbView, table_name:str) -> list[tuple[str,str,bool]]:
  'The value, text and selected state of every option, including the placeholder.'
  return [(o['value'], o.text, o['selected'].is_present) for o in v.table_select(table_name).find_all('option')]


def groups(v:DbView, table_name:str) -> list[tuple[str,str,int]]:
  'The label attribute, legend text and option count of every option group.'
  select = v.table_select(table_name)
  return [(g['label'], g.pick('legend').text, len(list(g.pick_all('option')))) for g in select.find_all('optgroup')]


# Option text is the unqualified table name, so that typeahead matches it; the value is the qualified name.
utest([
  ('', 'Table', False),
  ('users', 'users', False),
  ('"some table"', '"some table"', False),
  ('aux.logs', 'logs', True),
  ('aux.users', 'users', False)],
  options, multi_view, 'aux.logs')

# With no table selected, the placeholder is selected.
utest([('', 'Table', True), ('users', 'users', False), ('"some table"', '"some table"', False)], options, main_view, '')

# The button carries the schema prefix of the selected table, or the placeholder text when no table is selected.
utest('aux.', button_text, multi_view, 'aux.logs')
utest('', button_text, multi_view, 'users')
utest('Table', button_text, multi_view, '')
utest('aux.', button_text, aux_view, 'aux.logs')

# Each schema of a multiple schema view is a labeled group; the unnamed schema is labeled 'main'.
utest([('main', 'main', 2), ('aux', 'aux', 2)], groups, multi_view, '')

# A single schema view has no groups.
utest([], groups, main_view, '')
utest([], groups, aux_view, '')
