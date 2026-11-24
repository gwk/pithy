# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'''
Reusable functions that generate HTML parts.
'''


from typing import Any, Mapping
from urllib.parse import urlencode

from ..json import Json, parse_json
from ..strings import identifier_or_repr
from . import A, Div, Label, Li, MuAttrs, Ol, Select, Span, Ul


_context_keywords_ = ['components', 'dark mode', 'htmx', 'json visualization', 'pagination', 'theme selector', 'urlencode',
  'widgets']


def pagination_control(*, count:int|None, limit:int, offset:int, href:str='', hx_get:str='', params:Mapping[str,Any],
 link_attrs:MuAttrs|None=None, noun:str='result', page_count:int|None=None) -> Div:
  """
  Generate a pagination control component.

  Args:
    count (int | None): Total count of results. None if the query failed or the total is unknown.
    limit (int): Maximum number of results per page.
    offset (int): Offset of the current page.
    href (str): Base URL for pagination links.
    hx_get (str): hx-get attribute for pagination links (mutually exclusive with `href`).
    params (Mapping[str, str]): Parameters for generating pagination links.
    noun (str): Singular name for a result row, pluralized by appending "s".
    page_count (int | None): Number of results on the current page. Pass it to support an unknown total:
      when `count` is None, the control then states the range without a total and omits the last page link.
      The next page link is present whenever the page is full, so it can lead to an empty page.

  Returns:
    Div: Pagination control component as a Div element.

  Example usage:
    pagination = pagination_control(count=100, limit=20, offset=40, params={'param1': 'value1', 'param2': 'value2'})

  Notes:
    If both `href` and `hx_get` are empty, the links will have an empty path and thus lead to the current page.
  """

  if href and hx_get: raise ValueError("`href` and `hx_get` cannot both be provided")

  if link_attrs is None: link_attrs = {}

  first = A(cl='icon', _='⏮', **link_attrs)
  prev  = A(cl='icon', _='◀', **link_attrs)
  next_ = A(cl='icon', _='▶', **link_attrs)
  last  = A(cl='icon', _='⏭', **link_attrs)
  icons = (first, prev, next_, last)

  msg = Span(cl='msg')
  div = Div(*icons, msg, cl='pagination-control')

  if count is None and page_count is not None:
    if page_count: msg.append(f'{noun.capitalize()}s {offset + 1:,}-{offset + page_count:,}; total unknown.')
    elif offset: msg.append(f'No {noun}s at this offset.')
    else: msg.append(f'No {noun}s.')
    url_key, url = _pagination_url(href, hx_get, params)
    if offset > 0:
      first[url_key] = f'{url}offset=0'
      prev[url_key]  = f'{url}offset={max(0, offset - limit)}'
    if page_count >= limit:
      next_[url_key] = f'{url}offset={offset + limit}'
  elif count is None:
    msg.append('Query failed.')
  elif count == 0:
    msg.append(f'No {noun}s.')
  elif count <= limit and offset == 0:
    msg.append(f'{count} {noun}{"" if count == 1 else "s"}.')
  else:
    s = offset + 1
    l = min(offset + limit, count)
    if offset < count: msg.append(f'{s:,}-{l:,} of {count:,} {noun}s.')
    else: msg.append(f'No {noun}s at this offset.')

    url_key, url = _pagination_url(href, hx_get, params)
    last_offset = (count - 1) // limit * limit
    if offset > 0:
      first[url_key] = f'{url}offset=0'
      prev[url_key]  = f'{url}offset={min(last_offset, max(0, offset - limit))}'
    if l < count:
      next_[url_key] = f'{url}offset={offset + limit}'
      last[url_key]  = f'{url}offset={last_offset}'

  return div


def _pagination_url(href:str, hx_get:str, params:Mapping[str,Any]) -> tuple[str,str]:
  'Return the link attribute name and the URL prefix to which `offset=N` is appended.'
  use_hx = bool(hx_get)
  url = hx_get if use_hx else href
  if '#' in url: raise ValueError("`href`/`hx_get` cannot contain fragment character '#'")
  if '?' not in url: url += '?'
  elif not url.endswith('&'): url += '&'
  qp = f'{urlencode(tuple((k, str(v)) for k, v in params.items() if k != 'offset'))}'
  if qp: url += f'{qp}&'
  return ('hx-get' if use_hx else 'href'), url


def theme_selector(**label_attrs:Any) -> Label:
  '''
  Return a labeled select for choosing the auto, light or dark theme.
  The page must load pithy.js in the head; it restores the saved choice and connects the select by its id.
  `label_attrs` are applied to the label, e.g. `cl='nav-end'` to place it at the end of a navbar.
  '''
  return Label(Span('◐', cl='icon', aria_hidden='true'), ' ',
    Select(id='theme-mode', aria_label='Theme').options({'auto': 'Auto', 'light': 'Light', 'dark': 'Dark'}, value='auto'),
    for_='theme-mode', title='Theme', **label_attrs)


def hl_for_json_str(json_str:str) -> Ol|Ul|Span:
  '''
  Generate an HTML list representation of JSON data from a JSON string, returning either an Ol, Ul, or Span element.
  If the string does not parse, return a Span with the string repr.
  Otherwise, return the result of `hl_for_json`.
  '''
  try: json = parse_json(json_str)
  except Exception: return Span(repr(json_str))
  else: return hl_for_json(json)


def hl_for_json(json:Json) -> Ol|Ul|Span:
  '''
  Generate an HTML list representation of JSON data, returning either an Ol, Ul, or Span element.
  * Ordered lists are used for JSON arrays.
  * Unordered lists are used for JSON objects.
  * Spans are used for primitive JSON values (strings, numbers, booleans, null).
  '''
  if not isinstance(json, (dict, list)):
    return Span(repr(json))
  res = _hl_for_json(json)
  assert isinstance(res, (Ol, Ul))
  return res


def _hl_for_json(json:Json) -> Ol|Ul|int|float|str|bool:
  if isinstance(json, list):
    return  Ol(cl='json-array', start=0, _=[Li(_hl_for_json(el)) for el in json])
  if isinstance(json, dict):
    return Ul(cl='json-object',
      _=[Li(Span(cl='json-key', _=identifier_or_repr(k)), ': ', _hl_for_json(v))  for k, v in json.items()])
  return repr(json)
