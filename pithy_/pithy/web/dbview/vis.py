# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from typing import Any, Callable

from pithy.sqlite.parse import sql_parse_schema_table_column

from ...html import Span, Td, Wbr
from ...sqlite.util import sql_quote_qual_entity as qqe


_context_keywords_ = ['cell rendering', 'column visibility', 'database browser', 'datetime wrapping', 'foreign keys', 'sql',
  'sqlite']


ValRenderFn = Callable[[Any],Any]
CellRenderFn = Callable[[Any],Td]
_setattr = object.__setattr__


@dataclass(frozen=True)
class Vis:
  show:bool = True # Whether to show the column by default.
  cl:str = '' # CSS classes to add to the column cells.
  key:str = '' # The schema.table.column that this foreign key refers to, typically the other column's primary key.
  col:str = '' # The column in the joined table to display instead of the actual column.
  is_zero_valid:bool = False # Whether zero is a valid reference to look up; otherwise treat it as unset.
  fk_schema:str = '' # Filled in automatically.
  fk_table:str = '' # Filled in automatically.
  fk_col:str = '' # Filled in automatically.
  render:Callable[[Any],Any]|None = None # If None, DbView uses the `default_renders` entry for the column datatype, if any.
  renders_row:bool = False


  def __post_init__(self) -> None:
    if self.key or self.col:
      if not (self.key and self.col): raise ValueError(f'`key` and `col` must be specified together: {self}')
      s, t, c = sql_parse_schema_table_column(self.key)
      if not (t and c): raise ValueError(f'`key` must specify table and column (leading schema is optional): {self.key!r}')
      _setattr(self, 'fk_schema', s)
      _setattr(self, 'fk_table', t)
      _setattr(self, 'fk_col', c)


  @cached_property
  def fk_schema_table(self) -> str:
    return qqe(self.fk_schema, self.fk_table)


def dt_split_wrap(dts:str) -> Span:
  '''
  Render a datetime string so that it can wrap only between the date and the time.

  The separator can be a space or the ISO 8601 `T`. The `T` remains visible and begins the time part.
  '''
  d, sep, t = dts.partition(' ')
  if sep: return Span(_=[Span(cl='nowrap', _=d), ' ', Span(cl='nowrap', _=t)])
  d, sep, t = dts.partition('T')
  if sep: return Span(_=[Span(cl='nowrap', _=d), Wbr(), Span(cl='nowrap', _=sep + t)])
  return Span(_=dts)


default_renders:dict[type,ValRenderFn] = {
  datetime: dt_split_wrap,
}
'''
Maps a column datatype to the value renderer that DbView uses when a column's Vis has no `render`.

Only schemas declared in Python can have `datetime` columns; schemas parsed from SQL declare them as `str`.
To show the raw text of such a column, pass `render=str`.
'''
