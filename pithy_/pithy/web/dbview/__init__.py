# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import replace
from sqlite3 import complete_statement, Error as SqliteError
from typing import Any
from warnings import warn

from pithy.strings import abbr_initials, str_tree, str_tree_pairs
from pithy.url import fmt_url

from ...html import (A, Button, Details, Div, Form, HtmlNode, Input, Label, Legend, MuChild, Optgroup, Option, Pre, Present,
  Select, Selectedcontent, Span, Summary, Table as HtmlTable, Tbody, Td, Th, Thead, Tr)
from ...html.charts import BarSeries, chart_figure, LinearAxis
from ...html.parse import linkify
from ...html.parts import pagination_control
from ...sqlite import Conn, Row
from ...sqlite.conn import is_interrupt
from ...sqlite.keywords import sqlite_keywords
from ...sqlite.parse import sql_parse_schema_table
from ...sqlite.schema import Column, Schema, Table
from ...sqlite.util import sql_quote_entity as qe, sql_quote_qual_entity as qqe, sql_quote_val as qv
from ..errors import BadRequestError
from .vis import CellRenderFn, default_renders, ValRenderFn, Vis


_context_keywords_ = ['aggregate queries', 'database browser', 'foreign keys', 'group by', 'html table', 'pagination',
  'query interface', 'query plan', 'query timeout', 'read only', 'sql', 'sqlite']


count_order = 'COUNT(*) DESC'

default_limit = 100
max_limit = 1000
'The largest accepted `limit`. It bounds the size of the rendered table and chart.'

default_query_timeout = 2.0
'The default time limit in seconds for the queries of one `DbView.render` call.'

count_order_re = re.compile(r'\s*COUNT\(\*\)(?:\s+(ASC|DESC))?\s*(?:,|$)', re.IGNORECASE)
'Matches an order clause whose first term is the group count. Group 1 is the direction, if stated.'


class TableAbbrs:

  def __init__(self, *, schema:str, table:str, all_vis:Iterable[Vis]) -> None:
    self.schema_abbrs = TableAbbrs.abbreviate_schema_names({schema, *(vis.fk_schema for vis in all_vis if vis.key)})
    self.table_abbrs = Counter[str]()
    self.table_abbr = self.unique_abbr(schema, table) # The primary table takes the first, non-numbered abbreviation.

  @staticmethod
  def abbreviate_schema_names(schema_names:set[str]) -> dict[str,str]:
    if len(schema_names) <= 1: return { n : '' for n in schema_names } # If only one schema is present then we can omit it.
    tree = str_tree(sorted(schema_names))
    # We abbreviate by adding the first unique letter to each common prefix.
    return { prefix+suffix : prefix+suffix[:1] for prefix, suffix in str_tree_pairs(tree) }

  def simple_abbr(self, schema:str, table:str) -> str:
    'Generate a table abbreviation without concern for collision with other tables.'
    s = self.schema_abbrs[schema]
    t = abbr_initials(table)
    return f'{s}{t}'

  def unique_abbr(self, schema:str, table:str) -> str:
    '''
    Generate a unique table abbreviation for use within the query.
    Where simple_abbr would collide with a previously issued abbreviation, adds a number suffix.
    If the first abbreviation is an SQL keyword, it gets the suffix 0, so that the numbered sequence remains consistent.
    '''
    abbr = self.simple_abbr(schema, table)
    key = abbr.upper() # SQL identifiers are case-insensitive.
    n = self.table_abbrs[key]
    self.table_abbrs[key] += 1
    if n: return f'{abbr}{n}'
    if key in sqlite_keywords: return f'{abbr}0'
    return abbr



class DbView:
  '''
  An object that provides a web interface for running SQL queries.

  Custom accepts a comma-separated SQL result column list with optional AS aliases. In Count mode,
  the checked columns and custom expressions are the group keys. An empty selection counts all filtered rows.
  Set `visualize=bar` to chart those counts in query order on the current results page.

  The form describes one query. `limit` and `offset` are its LIMIT and OFFSET clauses, and they also define the results page.
  Two guards bound the cost of a request. `limit` cannot exceed `max_limit`, which bounds the rendered output.
  The queries of one `render` call share a time limit of `query_timeout` seconds, which bounds the work done by SQLite;
  pass None to disable it. A query that exceeds the time limit is reported as an error.
  The time limit is cooperative and does not cover lock waits; see `pithy.sqlite.conn.QueryDeadline`.
  If only the total count exceeds it, the results page is shown without a total.

  The `custom`, `where` and `order_by` parameters accept raw SQL, so the endpoint must be restricted to trusted users.
  `render` refuses connections that do not have `PRAGMA query_only` set.
  Note that `mode='ro'` alone is insufficient, because it still permits writes to temp tables and writable attached databases.
  '''

  def __init__(self,
    schemas:Iterable[Schema],
    vis: dict[str,dict[str,dict[str,Vis|bool]]], # Maps schema -> table -> column -> Vis|bool.
    order_by: dict[str,dict[str,str]]|None=None,
    query_timeout: float|None=default_query_timeout,
  ) -> None:

    self.schemas = { s.name : s for s in schemas }
    self.query_timeout = query_timeout
    self.validate_vis(vis)

    def _vis_for(schema:str, table:str, col:Column) -> Vis:
      v = vis.get(schema, {}).get(table, {}).get(col.name, True)
      if isinstance(v, bool): v = Vis(show=v)
      elif isinstance(v, Vis):
        if v.key and not v.fk_schema: # Resolve an unqualified key to the schema of the table being viewed.
          v = replace(v, key=f'{qe(schema)}.{v.key}' if schema else v.key)
      else: raise TypeError(f'invalid vis; schema={schema!r}, table={table!r}, col={col.name!r}; vis: {v!r}')
      if v.render is None and (render := default_renders.get(col.datatype)):
        v = replace(v, render=render)
      return v

    self.vis:dict[str,dict[str,dict[str,Vis]]] = {
      s.name : { t.name : { c.name : _vis_for(s.name, t.name, c) for c in t.columns} for t in s.tables } for s in schemas }

    self.order_by:dict[str,dict[str,str]] = { s.name : {} for s in schemas }
    if order_by:
      for schema_name, schema_d in order_by.items():
        if schema_name not in self.order_by:
          raise ValueError(f'invalid `order_by` schema name: {schema_name!r}; valid names: {self.schemas.keys()}')
        schema = self.schemas[schema_name]
        for table_name, order_by_clause in schema_d.items():
          if table_name not in schema.tables_dict:
            raise ValueError(f'invalid `order_by` table name in schema {schema_name!r}: {table_name!r}; '
              f'valid names: {schema.tables_dict.keys()}')
          self.order_by[schema_name][table_name] = order_by_clause


  def validate_vis(self, vis:dict[str,dict[str,dict[str,Vis|bool]]]) -> None:
    'Raise ValueError for any `vis` key that does not name an existing schema, table or column, including foreign keys.'
    for schema_name, schema_d in vis.items():
      schema = self.schemas.get(schema_name)
      if schema is None: raise ValueError(f'invalid `vis` schema name: {schema_name!r}; valid names: {self.schemas.keys()}')
      for table_name, table_d in schema_d.items():
        table = schema.tables_dict.get(table_name)
        if table is None:
          raise ValueError(f'invalid `vis` table name in schema {schema_name!r}: {table_name!r}; '
            f'valid names: {schema.tables_dict.keys()}')
        for col_name, v in table_d.items():
          if col_name not in table.columns_dict:
            raise ValueError(f'invalid `vis` column name in table {schema_name!r}.{table_name!r}: {col_name!r}; '
              f'valid names: {table.columns_dict.keys()}')
          if isinstance(v, Vis) and v.key:
            fk_schema = self.schemas.get(v.fk_schema or schema_name)
            if fk_schema is None: raise ValueError(f'invalid `vis` key schema for {schema_name}.{table_name}.{col_name}: {v.key!r}')
            fk_table = fk_schema.tables_dict.get(v.fk_table)
            if fk_table is None: raise ValueError(f'invalid `vis` key table for {schema_name}.{table_name}.{col_name}: {v.key!r}')
            if v.fk_col not in fk_table.columns_dict:
              raise ValueError(f'invalid `vis` key column for {schema_name}.{table_name}.{col_name}: {v.key!r}')
            if v.col not in fk_table.columns_dict:
              raise ValueError(f'invalid `vis` col for {schema_name}.{table_name}.{col_name}: {v.col!r}; '
                f'valid names: {fk_table.columns_dict.keys()}')


  def render(self, *, path:str, params:Mapping[str,str], conn:Conn) -> Div:
    '''
    Render a div representing the controls and optionally the DB query result for the given query parameters.

    `path` is the URL path of the view, used as the form action and the base of result links.
    `params` maps each query parameter name to a single value.
    Invalid parameters raise `pithy.web.errors.BadRequestError`; this module is independent of any web framework.

    Load `dbview.css`, `dbview.js` and `charts.css` from `pithy.web.static`, e.g. `/static/pithy/dbview.js`.
    The view uses external scripts. Charts set their geometry with inline style attributes.

    The time limit is a progress handler of `conn`; see `pithy.sqlite.conn.QueryDeadline`.
    Other progress handlers of the connection stay in force, and their interruptions are reported in the same way.
    '''
    if not conn.run('PRAGMA query_only').one_col():
      raise ValueError('DbView.render requires a connection with PRAGMA query_only set.')

    if self.query_timeout is None: return self.render_view(path=path, params=params, conn=conn)
    with conn.deadline(self.query_timeout):
      return self.render_view(path=path, params=params, conn=conn)


  def render_view(self, *, path:str, params:Mapping[str,str], conn:Conn) -> Div:
    'Render the view for `render`, which has established the time limit on `conn`.'
    mode = params.get('mode', 'rows')
    if mode not in ('rows', 'count'): raise BadRequestError(f'Invalid query mode: {mode!r}.')
    counting = mode == 'count'
    visualize = params.get('visualize', '') if counting else ''
    if visualize not in ('', 'bar'): raise BadRequestError(f'Invalid visualization: {visualize!r}.')
    prefix = 'g-' if counting else 'c-'
    group_order = ''
    custom = params.get('custom', '').strip()
    custom_names:tuple[str,...] = ()
    input_error = unterminated_sql_error(params)

    if nst := self.get_schema_table(params):
      table_name, schema, table = nst
      table_vis = self.vis[schema.name][table.name]
      abbrs = TableAbbrs(schema=schema.name, table=table.name, all_vis=table_vis.values())

      if custom and not input_error:
        # Let SQLite parse the projection and resolve its names, including quoted aliases and unaliased expressions.
        try:
          description = conn.run(f'SELECT {custom}\nFROM {table_name} AS {abbrs.table_abbr} LIMIT 0').description
          custom_names = tuple(col[0] for col in description)
        except (SqliteError, ValueError) as e:
          input_error = query_error('Invalid custom columns', e, conn)

      en_col_names = {col.name for col in table.columns if prefix + col.name in params}
      if not en_col_names and not counting and not custom:
        en_col_names = {col.name for col in table.columns if table_vis[col.name].show} or {table.columns[0].name}

      en_col_spans = []
      for col in table.columns:
        checked = col.name in en_col_names
        checkbox = Input(name=prefix + col.name, type='checkbox', checked=Present(checked))
        if counting:
          checkbox['data-group-key'] = qqe(abbrs.table_abbr, col.name)
          checkbox['data-width'] = 2 if table_vis[col.name].key else 1
        en_col_spans.append(Label(cl='en-col', _=[checkbox, col.name]))
      if counting:
        en_cols = [col for col in table.columns if col.name in en_col_names]
        if keys := fmt_group_keys(abbrs.table_abbr, en_cols, table_vis, len(custom_names)):
          group_order = f'{count_order}, {keys}'

      order_by = params.get('order_by', '') or (group_order if counting else self.order_by[schema.name].get(table.name, ''))

      if not counting and not order_by and not table.primary_key: # Use implied ordering for compound keys.
        if (primary_col := table.primary_column) and primary_col.datatype is int:
          # Order by descending to see most recent rows first.
          order_by = f'{abbrs.table_abbr}.{primary_col.name} DESC'

    else:
      table_name = ''
      schema = None
      table = None
      abbrs = None
      en_col_names = set()
      en_col_spans = []
      order_by = ''

    div = Div(cl='dbview')
    form = div.append(Form(cl='dbview-query kv-grid-max', action=path, autocomplete='off'))
    #^ autocomplete off is important for the table select input,
    #^ which otherwise remembers the current value when the user presses the back button.

    form.extend(
      Label('Table:'),
      Div(self.table_select(table_name)),

      Label('Mode:', id='dbview-mode-label'),
      Div(cl='input-labels-inline', role='radiogroup', aria_labelledby='dbview-mode-label', _=[Label(Input(type='radio', name='mode', value=value, checked=Present(value == mode)), label)
          for value, label in [('rows', 'Rows'), ('count', 'Count')]]),
    )

    if not counting:
      form.extend(Label('Distinct:'), Div(Input(name='distinct', type='checkbox', checked=Present(params.get('distinct')))))

    form.extend(
      Label('Group by:' if counting else 'Columns:'),
      Div(id='columns', _=[
        *en_col_spans,
        Input(type='button', value='All', data_check='all'),
        Input(type='button', value='None', data_check='none'),
      ]),

      Label('Custom:', for_='dbview-custom'),
      Input(id='dbview-custom', name='custom', type='search', value=params.get('custom', ''), cl='clear-on-table-change',
        data_num_cols=len(custom_names)),

      Label('Where:'),
      Input(name='where', type='search', value=params.get('where', ''), cl='clear-on-table-change'),

      Label('Order by:'),
      Input(name='order_by', type='search', value=order_by, cl='clear-on-table-change',
        data_group_order=group_order, data_count_order=count_order),

      Label('Limit:', for_='dbview-limit'),
      Div(Input(id='dbview-limit', name='limit', type='number', min=1, max=max_limit,
        value=params.get('limit') or default_limit, data_default=default_limit, cl='clear-on-table-change')),

      Label('Offset:', for_='dbview-offset'),
      Div(Input(id='dbview-offset', name='offset', type='number', min=0, value=params.get('offset') or 0, data_default=0,
        cl='clear-on-table-change')),
    )

    if counting:
      form.extend(Label('Visualize:', for_='dbview-visualize'), Div(Select(id='dbview-visualize', name='visualize', _=[
        Option(value='', _='None'), Option(value='bar', selected=Present(visualize == 'bar'), _='Bar chart')])))

    form.extend(
      Label(),
      Div(Input(type='submit', value='Run Query')),
    )

    if input_error:
      div.append(Details(Summary('Error'), Pre(cl='detail', _=input_error), open=''))
    elif table_name:
      assert schema
      assert table
      assert abbrs is not None
      div.extend(
        self.render_table(conn=conn, schema=schema, table=table, abbrs=abbrs, path=path, params=params,
          en_col_names=en_col_names, order_by=order_by, counting=counting, custom=custom, custom_names=custom_names))

    return div


  def table_select(self, table_name:str) -> Select:
    '''
    Return the table select, with one option group per schema.

    `table_name` is the normalized name of the selected table, or the empty string.
    The markup is a customizable select; dbview.css lays the groups out as columns where `appearance: base-select` is supported.
    The text of each option is the unqualified table name, so that typing a table name selects it.
    The button shows the qualified name of the selected table: the schema prefix is rendered here,
    followed by the browser's clone of the selected option.
    When no table is selected, the button also carries its own copy of the placeholder text.
    Each group carries its label twice: the legend is what a customizable select displays and the stylesheet can style,
    while the `label` attribute serves native selects.
    Older HTML parsers drop the button, div and legends, leaving a native select of unqualified names in labeled groups.
    A view of a single schema has no groups, because the label would carry no information.
    '''
    grouped = len(self.schemas) > 1
    groups:list[HtmlNode] = []
    selected_prefix:list[HtmlNode] = []
    for s in self.schemas.values():
      options = []
      for t in s.tables:
        name = qqe(s.name, t.name)
        selected = (name == table_name)
        if selected and s.name: selected_prefix = [Span(cl='schema', _=f'{qe(s.name)}.')]
        options.append(Option(value=name, selected=Present(selected), _=qe(t.name)))
      if grouped:
        label = s.name or 'main'
        groups.append(Optgroup(label=label, _=[Legend(label), *options]))
      else:
        groups.extend(options)

    placeholder = [] if table_name else [Span(cl='placeholder', _='Table')]
    #^ WebKit does not clone a disabled option into the selected content, which would leave the button empty.
    #^ The stylesheet hides this copy wherever the selected content is not empty.

    return Select(name='table', _=[
        Button(Span(*selected_prefix, Selectedcontent(), *placeholder)),
        #^ The outer span keeps the name together as one item of the select's layout.
        Option(value='', disabled='', hidden='', selected=Present(not table_name), _='Table'),
        *([Div(cl='schemas', _=groups)] if grouped else groups), # The div lays out each child as a column.
      ])


  def get_schema_table(self, params:Mapping[str,str]) -> tuple[str,Schema,Table]|None:

    # The 'table' param is qualified and quoted, (e.g. 'schema.table' or '"some schema"."some table"').
    # The returned name is normalized so that it matches the generated select options.
    try: full_name = params['table']
    except KeyError: return None

    try: schema_name, table_name = sql_parse_schema_table(full_name)
    except ValueError as e: raise BadRequestError(f'Invalid table name: {full_name!r} ({e}).')

    try: schema = self.schemas[schema_name]
    except KeyError: raise BadRequestError(f'Invalid schema: {schema_name!r}.')

    try: table = schema.tables_dict[table_name]
    except KeyError: raise BadRequestError(f'Invalid table: {table_name!r}.')

    return qqe(schema.name, table.name), schema, table


  def render_table(self, *, conn:Conn, schema:Schema, table:Table, abbrs:TableAbbrs, path:str, params:Mapping[str,str],
   en_col_names:set[str], order_by:str, counting:bool, custom:str, custom_names:tuple[str,...]) -> list[HtmlNode]:
    '''
    Run the query and return the query, plan, and either the error or the paginated result table.

    `custom` is the stripped Custom parameter and `custom_names` are the result column names that it produces.
    In Count mode, `order_by` should name the group keys so that the order of tied groups is stable.
    If the count of the total is interrupted after the query succeeded, the page is rendered without a total.
    '''
    distinct = not counting and bool(params.get('distinct'))
    show_bars = counting and params.get('visualize') == 'bar'
    en_cols = [col for col in table.columns if col.name in en_col_names]
    where = params.get('where', '')

    limit = int_param(params, 'limit', default=default_limit, min=1, max=max_limit)
    offset = int_param(params, 'offset', default=0, min=0)

    table_vis = self.vis[schema.name][table.name]

    columns_part, from_clause, col_headers, render_cell_fns = fmt_select_cols(
      schema=schema.name, table=table.name, abbrs=abbrs, path=path, cols=en_cols,
      table_vis=table_vis, counting=counting, custom=custom, custom_names=custom_names)

    group_keys = fmt_group_keys(abbrs.table_abbr, en_cols, table_vis, len(custom_names)) if counting else ''
    group_clause = f'\nGROUP BY {group_keys}' if group_keys else ''
    distinct_clause = (' DISTINCT' if distinct else '')
    where_clause = f'\nWHERE ({where}\n)' if where else ''
    #^ The parentheses confine the raw SQL to a single expression, so that it cannot add clauses or comment out what follows.
    #^ The newline terminates a trailing line comment.
    order_by_clause = f'\nORDER BY {order_by}' if order_by else ''

    unpaged_query = f'SELECT{distinct_clause}{columns_part}{from_clause}{where_clause}{group_clause}'
    query = f'{unpaged_query}{order_by_clause}\nLIMIT {limit} OFFSET {offset}'

    c = conn.cursor()
    error = ''
    try:
      plan = fmt_query_plan(c.run(f'EXPLAIN QUERY PLAN {query}'))
    except (SqliteError, ValueError) as e:
      error = query_error('Explain query failed', e, conn)
      plan = ''

    rows = []
    points:list[tuple[str,int]] = []
    if not error:
      try:
        for row in c.run(query):
          cells = [rcf(row) for rcf in render_cell_fns]
          rows.append(Tr(_=cells))
          if show_bars:
            label = ' / '.join(cell.text or 'EMPTY' for cell in cells[:-1]) or 'Total'
            points.append((label, row[-1]))
      except (SqliteError, ValueError) as e:
        error = query_error('Query failed', e, conn)

    count:int|None = None
    if not error:
      if 0 < len(rows) < limit: count = offset + len(rows)
      else:
        try:
          if distinct or counting or custom_names:
            # Count result rows, including groups and distinct NULLs.
            count_query = f'SELECT COUNT(*) FROM ({unpaged_query})'
          else:
            count_query = f'SELECT COUNT(){from_clause}{where_clause}'
          count = c.run(count_query).one_col()
        except (SqliteError, ValueError) as e:
          if not is_interrupt(e): error = f'Count query failed: {e}'
          #^ The rows are already in hand, so a count that exceeds the time limit leaves the total unknown.


    parts:list[HtmlNode] = [
      Details(Summary('Query'), Pre(cl='detail', _=query)),
    ]

    if plan:
      parts.append(Details(Summary('Plan'), Pre(cl='detail', _=plan)))

    if error:
      parts.append(Details(Summary('Error'), Pre(cl='detail', _=error), open=''))
    else:
      if points: parts.append(count_chart(points, offset=offset, total=count, order_by=order_by))
      pagination = pagination_control(count=count, limit=limit, offset=offset, params=params,
        noun='group' if group_keys else 'result', page_count=len(rows))
      parts.append(Div(cl='paginated-table', _=[
        pagination,
        Div(id='results', cl='overflow-x-auto', _=HtmlTable(
          Thead(Tr(_=col_headers)),
          Tbody(_=rows))),
        pagination,
      ]))

    return parts


def query_error(label:str, exc:Exception, conn:Conn) -> str:
  'Return the message for a failed query. An interruption is described by the reason that the progress handler gave.'
  if is_interrupt(exc) and conn.interrupt_reason: return f'{label}: {conn.interrupt_reason}.'
  return f'{label}: {exc}'


def count_chart(points:list[tuple[str,int]], *, offset:int, total:int|None, order_by:str) -> HtmlNode:
  '''
  Return the bar chart for one page of Count mode results.

  `points` are the label and count of each group on the page, in query order.
  `total` is the number of groups in the whole result, or None if it is unknown.
  '''
  title = count_chart_title(num=len(points), offset=offset, total=total, order_by=order_by)
  # Group keys can share display text. Number the groups on such pages to give each bar a unique category.
  if len({label for label, _ in points}) < len(points):
    points = [(f'{i}. {label}', n) for i, (label, n) in enumerate(points, offset + 1)]
  y = LinearAxis(tick_step=1 if max(n for _, n in points) <= 10 else 0)
  return chart_figure(title=title, y=y, series=[BarSeries(name='Count', points=points)])


def count_chart_title(*, num:int, offset:int, total:int|None, order_by:str) -> str:
  '''
  Return the chart title for `num` groups starting at `offset`, stating which part of the result they are.

  A chart of the whole result is titled 'Counts'.
  The first page is 'Top' or 'Bottom' when the first term of `order_by` is the count, descending or ascending.
  Any other page states its range and quotes `order_by`, because raw SQL cannot be summarized reliably.
  The total is omitted when it is unknown.
  '''
  if offset == 0 and total == num: return 'Counts'
  of_total = '' if total is None else f' of {total:,}'
  if offset == 0 and (m := count_order_re.match(order_by)):
    end = 'Top' if (m[1] or '').upper() == 'DESC' else 'Bottom'
    return f'Counts, {end} {num:,}{of_total}'
  order = f', ordered by {order_by}' if order_by else ''
  return f'Counts, {offset + 1:,}-{offset + num:,}{of_total}{order}'


def fmt_query_plan(rows:Iterable[Row]) -> str:
  'Format EXPLAIN QUERY PLAN rows (id, parent, notused, detail) as indented lines.'
  depths = {0: 0} # The root parent id is 0.
  lines = []
  for id_, parent, _, detail in rows:
    depth = depths.get(parent, 0)
    depths[id_] = depth + 1
    lines.append('  ' * depth + detail)
  return '\n'.join(lines)


def fmt_group_keys(abbr:str, cols:Iterable[Column], table_vis:dict[str,Vis], num_custom:int) -> str:
  '''
  Return the comma-separated group keys for the given columns followed by `num_custom` custom expressions.

  Columns are named with the table abbreviation.
  Custom expressions are named by result position, so that an alias matching a source column still groups by the expression.
  '''
  keys = []
  width = 0
  for col in cols:
    keys.append(qqe(abbr, col.name))
    width += 2 if table_vis[col.name].key else 1 # A lookup also projects its display value.
  keys.extend(str(width + i) for i in range(1, num_custom + 1))
  return ', '.join(keys)


def unterminated_sql_error(params:Mapping[str,str]) -> str:
  '''
  Return an error message if a raw SQL parameter leaves a comment, string or quoted name open.

  SQLite accepts an unterminated block comment and treats it as running to the end of the statement,
  so such a parameter would otherwise silently remove the rest of the generated query, including the LIMIT clause.
  '''
  for name, label in [('custom', 'Custom'), ('where', 'Where'), ('order_by', 'Order by')]:
    if not complete_statement(params.get(name, '') + '\n;'):
      return f'Invalid input: {label} has an unterminated comment, string or quoted name.'
  return ''


def int_param(params:Mapping[str,str], name:str, *, default:int, min:int, max:int=(1 << 63) - 1) -> int:
  'Parse an optional integer query parameter within the supported SQLite range.'
  raw = params.get(name, '')
  if not raw: return default
  try: val = int(raw)
  except ValueError: raise BadRequestError(f'Invalid {name}: {raw!r}.')
  if val < min: raise BadRequestError(f'Invalid {name}: {val}; must be at least {min}.')
  if val > max: raise BadRequestError(f'Invalid {name}: {val}; must be at most {max}.')
  return val


sentinel_str = '\x10\xf8'
sentinel_sql = 'char(0x10, 0xF8)'

def fmt_select_cols(schema:str, table:str, abbrs:TableAbbrs, path:str, cols:list[Column], table_vis:dict[str,Vis], *,
 counting:bool=False, custom:str='', custom_names:tuple[str,...]=()) -> tuple[str,str,list[Th],list[CellRenderFn]]:
  '''
  Return "[cols...]", "FROM/JOIN ...", the rendered table header names, and a list of render functions for each column.
  The columns string has a leading space.
  The from string has a leading newline.
  '''

  column_parts:list[str] = []
  line_len = 0
  def append_col_part(col_name:str) -> None:
    'Append a column name to the SELECT clause, wrapping lines as needed.'
    nonlocal line_len
    if column_parts:
      column_parts.append(',')
      line_len += 1
    if line_len + len(col_name) >= 128:
      column_parts.append('\n  ')
      line_len = 2
    else:
      column_parts.append(' ')
      line_len += 1
    column_parts.append(col_name)
    line_len += len(col_name)

  t_abbr = abbrs.table_abbr

  from_parts:list[str] = [f'\nFROM {qqe(schema, table)} AS {t_abbr}']

  col_headers = []
  render_cell_fns:list[CellRenderFn] = []

  for col in cols:
    qcol = qe(col.name)
    qual_col = f'{t_abbr}.{qcol}'
    vis = table_vis[col.name]
    # Group keys can use value renderers. A group has no individual source row to pass to a row renderer.
    render_fn = None if counting and vis.renders_row else vis.render
    if vis.key:
      # Generate a scalar subquery to show the desired visualization column.
      # We need to select two columns: the actual column value (for the tooltip and link),
      # and the subquery value for the visible text.
      th = Th(Details(Summary(cl='disclosure-flush', _=qcol), f'{qe(vis.fk_table)}.{qe(vis.col)}')) # The column header.
      sq_col_name = f'{col.name}:{vis.fk_schema}.{vis.fk_table}.{vis.col}' # The subquery column needs a unique name.
      sq_t_abbr = abbrs.unique_abbr(vis.fk_schema, vis.fk_table)
      #^ The subquery table abbreviation, used in the correlated scalar subquery.
      append_col_part(qcol) # The actual column value is needed to render the tooltip and link.

      valid_key_clause = '' if vis.is_zero_valid else f'{qual_col}!=0 AND '
      append_col_part(f'(SELECT IFNULL({sq_t_abbr}.{qe(vis.col)}, {sentinel_sql}) FROM {vis.fk_schema_table} AS {sq_t_abbr}'
        f' WHERE {valid_key_clause}{sq_t_abbr}.{qe(vis.fk_col)}={qual_col}) AS {qe(sq_col_name)}')

      cell_fn = mk_cell_sq(col, vis, sq_col_name=sq_col_name, app_path=path, render_fn=render_fn, renders_row=vis.renders_row)
    else:
      th = Th(col.name)
      append_col_part(qcol)
      if render_fn:
        cell_fn = mk_cell_rendered(col, render_fn=render_fn, renders_row=vis.renders_row)
      else:
        cell_fn = mk_cell_plain(col)
    col_headers.append(th)
    if vis.cl:
      cell_fn = mk_cl_wrapper(cell_fn, vis.cl)
    render_cell_fns.append(cell_fn)

  if custom_names:
    append_col_part(custom)
    if counting and '--' in custom: column_parts.append('\n') # Terminate any trailing line comment before the count.
    for idx, name in enumerate(custom_names, start=-len(custom_names)-int(counting)):
      col_headers.append(Th(name))
      render_cell_fns.append(mk_cell_plain(idx))

  if counting:
    append_col_part('COUNT(*)')
    col_headers.append(Th('Count'))
    render_cell_fns.append(lambda row: Td(cl='num', _=row[-1]))

  return ''.join(column_parts), ''.join(from_parts), col_headers, render_cell_fns


def mk_cell_plain(col:Column|int) -> CellRenderFn:
  '''
  Render a schema column by name, or a computed column by result position.
  '''
  key = col.name if isinstance(col, Column) else col
  def cell_plain(row:Row) -> Td:
    val = row[key]
    if val is None: return Td(cl='null', _='NULL')
    return Td(_=linkify(str(val)))

  return cell_plain


def mk_cell_rendered(col:Column, render_fn:ValRenderFn, renders_row:bool) -> CellRenderFn:
  '''
  Create a cell value rendering function for the given column, with no join but a custom render function.
  '''

  def cell_rendered(row:Row) -> Td:
    val = row[col.name]
    cl, display_val = try_vis_render(render_fn, val, row if renders_row else val)
    return Td(cl=cl, _=display_val)

  return cell_rendered


def mk_cell_sq(col:Column, vis:Vis, *, sq_col_name:str, app_path:str, render_fn:ValRenderFn|None, renders_row:bool) \
 -> CellRenderFn:
  '''
  Create a cell value rendering function for the given column (with subquery), and possibly a custom render function.
  '''
  assert vis.key
  assert sq_col_name

  def cell_sq(row:Row) -> Td:
    val = row[col.name]
    sq_val = row[sq_col_name]
    if sq_val is None: # The subquery returned no match.
      if val is None:
        return Td(cl='unjoined null', _='NULL')
      else:
        return Td(cl='unjoined', _=val)
    display_val: MuChild
    if sq_val == sentinel_str: # The subquery matched but the value was NULL, converted to the sentinel string.
      cl = 'null'
      display_val = 'NULL'
    elif render_fn:
      cl, display_val = try_vis_render(render_fn, sq_val, row if renders_row else sq_val)
    elif sq_val == '':
      cl = 'empty'
      display_val = 'EMPTY'
    else:
      cl = ''
      display_val = str(sq_val)
    where = f'{qe(vis.fk_col)}={qv(val)}'
    return Td(cl=('joined', cl), _=A(href=fmt_url(app_path, table=vis.fk_schema_table, where=where), title=val, _=display_val))

  return cell_sq


def mk_cl_wrapper(cell_fn:CellRenderFn, cl:str) -> CellRenderFn:
  '''
  Create a cell value rendering function that wraps the given cell function and adds the given CSS class to the result cell.
  '''
  def cell_cl_wrapper(row:Row) -> Td:
    td = cell_fn(row)
    td.append_class(cl)
    return td

  return cell_cl_wrapper


def try_vis_render(render_fn:ValRenderFn, val:Any, render_arg:Any) -> tuple[str,MuChild]:
  '''
  Try to render the given value using the given render function.
  Returns (css_class, rendered_value).
  Catches and logs exceptions, returning an error class/value pair.
  '''
  if val is None: return ('null', 'NULL')
  try:
    rendered = render_fn(render_arg)
    if not isinstance(rendered, MuChild): rendered = str(rendered)
    return ('', rendered)
  except Exception as e:
    warn(f'vis render error; fn={getattr(render_fn, "__qualname__", repr(render_fn))}; exc={e}; {val=!r}')
    return ('error', str(val))
