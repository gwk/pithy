# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from urllib.parse import urlencode

from pithy.html import Div
from pithy.web.dbview import count_chart_title, DbView
from pithy.web.dev.dbview import library_dbview, open_library_db
from starlette.exceptions import HTTPException
from starlette.requests import Request
from utest import utest, utest_exc, utest_seq, utest_val


def count_request(*groups:str, **params:str) -> Request:
  keys = {f'g-{col}': 'on' for col in groups}
  query = urlencode({'table': 'books', 'mode': 'count', **keys, **params})
  return Request({'type': 'http', 'path': '/dbview', 'headers': [], 'query_string': query.encode()})


def render(*groups:str, **params:str) -> Div:
  with open_library_db().closing() as conn:
    return library_dbview.render(count_request(*groups, **params), conn)


def page(*groups:str, **params:str) -> tuple[str,list[list[str]]]:
  view = render(*groups, **params)
  rows = [[cell.text for cell in row.pick_all('td')] for row in view.find('tbody').pick_all('tr')]
  return view.find_first(cl='msg').text, rows


utest(('1 result.', [['89']]), page)
utest(('1 result.', [['0']]), page, where='0')
utest(('No groups.', []), page, 'year', where='0')

utest(('1-2 of 32 groups.', [['Jane Austen', '5'], ['Charles Dickens', '5']]), page, 'author_id', limit='2')
utest(('3-4 of 32 groups.', [['Fyodor Dostoevsky', '4'], ['NULL', '3']]), page, 'author_id', limit='2', offset='2')
utest(('No groups at this offset.', []), page, 'author_id', limit='2', offset='40')
utest_exc(HTTPException(400, 'Invalid limit: 1001; must be at most 1000.'), page, limit='1001')
utest_exc(HTTPException(400, 'Invalid limit: 0; must be at least 1.'), page, limit='0')
utest(('2 groups.', [['NULL', '3'], ['31', '1']]), page, 'author_id', where='author_id IS NULL OR author_id=31')

# Ties sort by all selected keys in schema order.
utest(('2 groups.', [['Jane Austen', '1811', '1'], ['Jane Austen', '1813', '1']]), page, 'year', 'author_id',
  where='author_id=1 AND year<=1813')

# A row renderer can depend on other fields, even when both happen to be group keys.
utest(('1 group.', [['1775', '1817', '1']]), page, 'born', 'died', table='authors', where='id=1')


year_added = "strftime('%Y', added_at) AS year"
utest(('1 group.', [['2025', '89']]), page, custom=year_added)
utest(('1 group.', [['Jane Austen', '2025', '5']]), page, 'author_id', custom=year_added, where='author_id=1')
utest(('2-2 of 9 groups.', [['08', '11']]), page, custom="strftime('%m', added_at)", limit='1', offset='1')


def chart_labels(*groups:str, **params:str) -> list[str]:
  view = render(*groups, **params)
  chart = view.pick_opt('figure')
  return [span.text for span in chart.find(cl='categorical').find_all(cl='label')] if chart else []


utest(['Fyodor Dostoevsky', 'NULL'], chart_labels, 'author_id', visualize='bar', offset='2', limit='2')
utest(['Jane Austen / 2025'], chart_labels, 'author_id', visualize='bar', custom=year_added, where='author_id=1')
utest(['1. NULL', '2. NULL'], chart_labels, visualize='bar', custom="CASE WHEN author_id=1 THEN 'NULL' END")
utest(['Total'], chart_labels, visualize='bar', where='0')
utest([], chart_labels, 'year', visualize='bar', where='0')
utest([], chart_labels, 'year')
utest([], chart_labels, mode='rows', visualize='bar')


def chart_title(*groups:str, **params:str) -> str:
  return render(*groups, visualize='bar', **params).find('figcaption').text

utest('Counts', chart_title, 'author_id')
utest('Counts', chart_title)
utest('Counts, Top 2 of 32', chart_title, 'author_id', limit='2')
utest('Counts, Bottom 2 of 32', chart_title, 'author_id', limit='2', order_by='count(*), author_id')
utest('Counts, 3-4 of 32, ordered by COUNT(*) DESC, b.author_id', chart_title, 'author_id', limit='2', offset='2')
utest('Counts, 31-32 of 32, ordered by COUNT(*) DESC, b.author_id', chart_title, 'author_id', limit='10', offset='30')
utest('Counts, 1-2 of 32, ordered by author_id', chart_title, 'author_id', limit='2', order_by='author_id')

utest('Counts, Bottom 5 of 1,234', count_chart_title, num=5, offset=0, total=1234, order_by='COUNT(*) ASC')
utest('Counts, Top 5', count_chart_title, num=5, offset=0, total=None, order_by='COUNT(*) DESC, a')
utest('Counts, 1-5 of 9, ordered by COUNT(*) * -1', count_chart_title, num=5, offset=0, total=9, order_by='COUNT(*) * -1')
utest('Counts, 1-5 of 9, ordered by COUNT(*) DESC NULLS LAST', count_chart_title, num=5, offset=0, total=9,
  order_by='COUNT(*) DESC NULLS LAST')
utest('Counts, 6-7', count_chart_title, num=2, offset=5, total=None, order_by='')


# A query that exceeds the time limit is reported as an error.
endless = '(WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT COUNT(*) FROM r)'
with open_library_db().closing() as conn:
  view = DbView(library_dbview.schemas.values(), vis={}, query_timeout=0.01).render(count_request(where=endless), conn)
utest_val('Query failed: time limit of 0.01 seconds exceeded.', list(view.find_all('pre'))[-1].text)
utest_seq([], view.find_all, 'tbody')


def num_rows(view:Div) -> int: return len(list(view.find('tbody').pick_all('tr')))


# An interrupted count leaves the total unknown. The count is the first statement to follow the fetch of a full page.
for offset, msg in [('0', 'Groups 1-2; total unknown.'), ('2', 'Groups 3-4; total unknown.')]:
  with open_library_db().closing() as conn:
    counting = False
    def trace(sql:str) -> None:
      global counting
      counting = sql.startswith('SELECT COUNT(*) FROM (')
    conn.set_trace_callback(trace)
    conn.progress_steps = 1
    with conn.add_progress_handler(lambda steps: 'count interrupted' if counting else None):
      view = library_dbview.render(count_request('author_id', limit='2', offset=offset, visualize='bar'), conn)
    utest_val('count interrupted', conn.interrupt_reason)
    utest_val(msg, view.find_first(cl='msg').text)
    utest(2, num_rows, view)
    icons = view.find_first(cl='pagination-control').find_all(cl='icon')
    utest_val([offset != '0', offset != '0', True, False], ['href' in icon.attrs for icon in icons], 'first, prev, next, last')
utest_val('Counts, 3-4, ordered by COUNT(*) DESC, b.author_id', view.find('figcaption').text)


expressions = """printf('%s, %d', title, CAST(year AS INTEGER)) AS "title, year", NULL"""
utest(('1 result.', [['Pride and Prejudice, 1813', 'NULL']]), page, mode='rows', custom=expressions, where='id=1')
utest(('1 result.', [['89']]), page, mode='rows', custom='COUNT(*) AS total', limit='1')

view = render(mode='rows', custom=expressions, where='0')
utest_val(['title, year', 'NULL'], [col.text for col in view.find_all('th')])
utest_val('Error', render(custom='strftime(').find('summary').text)

# Duplicate output names still refer to distinct values in the result row.
view = render(mode='rows', custom='id+1 AS id', where='b.id=1', **{'c-id': 'on'})
utest_val(['1', '2'], [cell.text for cell in view.find_all('td')])


# Raw SQL fragments cannot comment out or extend the generated query.
utest(('1 result.', [['89']]), page, where='1 -- c')
utest(('1-1 of 89 results.', [['1813']]), page, mode='rows', custom='year -- c', where='1 -- c', order_by='id', limit='1')
utest(('2-2 of 71 groups.', [['1869', '3']]), page, custom='year -- c', limit='1', offset='1')
for where in ['1 /* c', '1 LIMIT 5', '1 GROUP BY year']:
  utest_val('Error', [el.text for el in render(where=where).find_all('summary')][-1], where)

# SQLite would accept an unterminated block comment and drop the rest of the query, including the limit.
for name in ['custom', 'where', 'order_by']:
  utest_val(['Error'], [el.text for el in render(**{name: '1 /* c'}).find_all('summary')], name)
utest(('1-1 of 89 results.', [['1813', '/*']]), page, mode='rows', custom="year /* c */, '/*' -- /*",
  order_by='id /* c */', limit='1')
