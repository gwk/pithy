# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'''
Convert text containing ANSI Select Graphic Rendition (SGR) escape sequences into HTML nodes.

`sgr_pre` is the entry point; it returns a `Pre` element suitable for embedding in a larger page.

SGR state persists until changed, regardless of line breaks, and attributes can be reset independently in any order.
That does not map onto properly nested elements, so each run of text is emitted as a single `Span`
whose classes describe the complete graphic state.
Each line is wrapped in a `sgr-line` span that contains its runs and its trailing newline.

Two other terminal behaviors are approximated:
* Erase-line (`CSI K`, `CSI 0K`, `CSI 2K`) with a background color set fills the rest of the line with that color.
  It is rendered as an empty `sgr-fill` span at the end of the line, which `sgr_css` stretches to the right edge.
  The line also gets the `sgr-filled` class, which makes it a flex row.
* A carriage return discards the text written so far on the line, so that progress output shows only its final state.
  This is exact when each rewrite covers or erases the previous one, which is the common case.

All other escape sequences (cursor movement, OSC titles and hyperlinks, etc.) are removed.
By default, remaining control characters and concealed text are made visible, so that the displayed text matches
the text content; see `sgr_pre`.

The sixteen palette colors and the text attributes are expressed as CSS classes with the `sgr-` prefix; see `sgr_css`.
Colors from the 256-color palette beyond the first sixteen, and 24-bit colors, are expressed as inline `style` attributes.

Include `sgr_css` in the page to style the emitted classes.
'''

from dataclasses import dataclass, replace
from re import compile as re_compile
from typing import Literal

from ..unicode.control_pictures import c0_del_to_pictures, c0_to_pictures
from . import Pre, Samp, Span


_context_keywords_ = ['ansi colors', 'ansi escape codes', 'ansi to html', 'console output', 'escape sequences',
  'terminal colors', 'terminal output']


type SgrColor = int|str|None
'''
A color in an `SgrStyle`.
An int is an index into the sixteen-color palette, rendered as a class.
A str is a CSS hex color, rendered as an inline style. None is the default color.
'''


@dataclass(frozen=True, slots=True)
class SgrStyle:
  'The graphic rendition state that applies to a run of text.'
  bold:bool = False
  dim:bool = False
  italic:bool = False
  underline:bool = False
  blink:bool = False
  invert:bool = False
  hidden:bool = False
  strike:bool = False
  fg:SgrColor = None
  bg:SgrColor = None


  def span(self, text:str, *classes:str) -> Span|str:
    '''
    Return `text` wrapped in a `Span` representing this style, with `classes` first in the class list.
    Return `text` itself if the style is the default and there are no extra classes.
    '''
    if self == default_style and not classes: return text
    return Span(attrs_by_ref=self.attrs(*classes), _=[text])


  def attrs(self, *classes:str) -> dict[str,str]:
    'Return the `class` and `style` attributes representing this style, with `classes` first in the class list.'
    class_list = [*classes, *(f'sgr-{name}' for name in _flag_names if getattr(self, name))]
    fg, bg = (self.bg, self.fg) if self.invert else (self.fg, self.bg)
    styles:list[str] = []
    for prop, color in (('fg', fg), ('bg', bg)):
      if isinstance(color, int): class_list.append(f'sgr-{prop}-{color}')
      elif isinstance(color, str): styles.append(f'{_css_props[prop]}: {color}')
    attrs:dict[str,str] = {}
    if class_list: attrs['class'] = ' '.join(class_list)
    if styles: attrs['style'] = '; '.join(styles)
    return attrs


default_style = SgrStyle()


def sgr_pre(text:str, *, control_chars:Literal['replace','strip']='replace',
 concealed:Literal['reveal','strip','hide']='reveal') -> Pre:
  '''
  Convert terminal output `text` into a `Pre` element with class `sgr`, containing a single `Samp`.

  The `Samp` contains one `sgr-line` span per line.
  The graphic state carries across lines, as it does in a terminal.
  Within a line, each styled run becomes a `Span` and unstyled runs are plain strings.
  Consecutive runs with the same style are merged.

  The defaults for `control_chars` and `concealed` make the visible text match the text content,
  so that untrusted output cannot show one thing and copy as another.

  Control characters other than tab, newline and carriage return that remain after escape sequences are removed
  are handled according to `control_chars`. Bidirectional embedding, override and isolate characters are included;
  they can reorder displayed text, as in "Trojan Source" attacks. Bidirectional marks (LRM, RLM, ALM) are left alone.
  * 'replace': C0 controls and DEL become the corresponding Unicode control pictures, e.g. '\\x07' becomes U+2407.
    C1 controls have no pictures, so each becomes the picture for ESC followed by its 7-bit equivalent,
    e.g. '\\x9b' (the 8-bit CSI) becomes U+241B followed by '['.
    Bidirectional characters also have no pictures, so each becomes its abbreviation in angle brackets, e.g. '⟨RLO⟩'.
  * 'strip': they are removed.

  Concealed text (SGR 8) is handled according to `concealed`:
  * 'reveal': the text is shown, marked with the `sgr-concealed` class.
  * 'strip': the text is removed.
  * 'hide': the text is hidden with the `sgr-hidden` class, as a terminal would; it remains present when copied.
  '''
  table = _control_tables[control_chars]
  bodies = text.split('\n')
  last_has_newline = (bodies[-1] == '')
  if last_has_newline: bodies.pop()
  lines:list[Span] = []
  style = default_style
  for idx, body in enumerate(bodies):
    newline = last_has_newline or idx < len(bodies) - 1
    line, style = _sgr_line(body, newline, style, table, concealed)
    lines.append(line)
  return Pre(cl=['sgr'], _=[Samp(_=lines)])


def apply_sgr(style:SgrStyle, params:str) -> SgrStyle:
  '''
  Return the style that results from applying the SGR parameter string `params` (e.g. '1;31') to `style`.

  Empty parameters are treated as 0 (reset).
  Both the semicolon form (`38;5;n`, `38;2;r;g;b`) and colon form (`38:5:n`, `38:2::r:g:b`) of extended colors are supported.
  Unrecognized codes are ignored.
  A sequence containing a parameter longer than four digits is malformed and ignored entirely;
  this also avoids Python's limit on integer string conversion.
  '''
  if _long_param_re.search(params): return style
  fields = params.split(';')
  idx = 0
  while idx < len(fields):
    field = fields[idx]
    idx += 1
    if ':' in field:
      style = _apply_subparams(style, [int(s) if s else 0 for s in field.split(':')])
      continue
    code = int(field) if field else 0
    if code in (38, 48, 58): # Extended color; consumes subsequent fields.
      rest = [int(s) if s else 0 for s in fields[idx:idx+4]]
      color, consumed = _parse_extended_color(rest)
      if consumed == 0: break # Malformed; the remaining fields cannot be interpreted reliably.
      idx += consumed
      style = _set_extended_color(style, code, color)
    else:
      style = _apply_code(style, code)
  return style


sgr_palette = (
  '#000000', '#cd0000', '#00cd00', '#cdcd00', '#0000ee', '#cd00cd', '#00cdcd', '#e5e5e5',
  '#7f7f7f', '#ff0000', '#00ff00', '#ffff00', '#5c5cff', '#ff00ff', '#00ffff', '#ffffff',
)
'''
The default sixteen-color palette (xterm defaults).
In `sgr_css`, each color can be overridden by defining the CSS custom property `--sgr-{index}`.
'''


def _make_sgr_css() -> str:
  lines = [
    # The samp is as wide as the widest line, and at least as wide as the pre, so that fills reach a common right edge.
    '.sgr > samp { display: block; width: max-content; min-width: 100%; }',
    # Lines are blocks rather than flex rows unless they need a fill; flex rows lose blank lines from selected text.
    # The minimum height keeps empty lines from collapsing.
    '.sgr-line { display: block; min-height: 1lh; }',
    '.sgr-line.sgr-filled { display: flex; }',
    '.sgr-fill { flex-grow: 1; }',
    '.sgr-bold { font-weight: bold; }',
    '.sgr-dim { opacity: 0.5; }',
    '.sgr-italic { font-style: italic; }',
    '.sgr-underline { text-decoration-line: underline; }',
    '.sgr-strike { text-decoration-line: line-through; }',
    '.sgr-underline.sgr-strike { text-decoration-line: underline line-through; }',
    '.sgr-blink { text-decoration-line: blink; }',
    '.sgr-hidden { visibility: hidden; }',
    '.sgr-concealed { outline: 1px dashed; outline-offset: -1px; }',
    # Invert must precede the color rules so that explicit (swapped) colors override it.
    '.sgr-invert { color: var(--sgr-bg, Canvas); background-color: var(--sgr-fg, CanvasText); }',
  ]
  for prop in ('fg', 'bg'):
    for idx, color in enumerate(sgr_palette):
      lines.append(f'.sgr-{prop}-{idx} {{ {_css_props[prop]}: var(--sgr-{idx}, {color}); }}')
  return '\n'.join(lines) + '\n'


_css_props = {'fg': 'color', 'bg': 'background-color'}

sgr_css = _make_sgr_css()
'''
A stylesheet for the classes emitted by `sgr_pre`.

Inverted text with default colors uses the `--sgr-fg` and `--sgr-bg` custom properties,
falling back to the `CanvasText` and `Canvas` system colors.
'''


_flag_names = ('bold', 'dim', 'italic', 'underline', 'blink', 'invert', 'hidden', 'strike')

_long_param_re = re_compile(r'\d{5}')

_control_replacements:dict[int,str] = {
  **{ord(c): picture for c, picture in c0_del_to_pictures.items() if c not in '\t\n\r'},
  **{c: c0_to_pictures['\x1b'] + chr(c - 0x40) for c in range(0x80, 0xa0)},
  **{ord(c): f'⟨{abbr}⟩' for c, abbr in {
    '‪': 'LRE', '‫': 'RLE', '‬': 'PDF', '‭': 'LRO', '‮': 'RLO',
    '⁦': 'LRI', '⁧': 'RLI', '⁨': 'FSI', '⁩': 'PDI',
  }.items()},
}

_control_tables:dict[str,dict[int,str|None]] = {
  'replace': dict(_control_replacements),
  'strip': dict.fromkeys(_control_replacements),
}

_token_re = re_compile(r'''(?x)
  \x1b \[ (?P<sgr> [0-9;:]* ) m # SGR.
| \x1b \[ (?P<el> [0-2]? ) K # Erase in line.
| \x1b \[ [0-?]* [ -/]* [@-~] # Other CSI sequences.
| \x1b \] [^\x07\x1b\n]* (?: \x07 | \x1b\\ ) # OSC sequences, terminated by BEL or ST.
| \x1b [ -/]* [0-~] # Other escape sequences.
| (?P<cr> \r )
''')

_code_changes:dict[int,dict[str,bool|None]] = {
  1: {'bold': True},
  2: {'dim': True},
  3: {'italic': True},
  4: {'underline': True},
  5: {'blink': True},
  6: {'blink': True},
  7: {'invert': True},
  8: {'hidden': True},
  9: {'strike': True},
  21: {'underline': True}, # Double underline per ECMA-48.
  22: {'bold': False, 'dim': False},
  23: {'italic': False},
  24: {'underline': False},
  25: {'blink': False},
  27: {'invert': False},
  28: {'hidden': False},
  29: {'strike': False},
  39: {'fg': None},
  49: {'bg': None},
}


def _sgr_line(body:str, newline:bool, style:SgrStyle, control_table:dict[int,str|None],
 concealed:Literal['reveal','strip','hide']) -> tuple[Span,SgrStyle]:
  '''
  Convert the text of a single line, excluding its newline, into an `sgr-line` span.
  Return the span and the graphic state at the end of the line.
  '''
  body = body.rstrip('\r') # A carriage return before the newline has no visible effect.
  runs:list[tuple[SgrStyle,str]] = []
  fill:SgrColor = None
  pos = 0
  for m in _token_re.finditer(body):
    if m.start() > pos: _add_run(runs, style, body[pos:m.start()])
    pos = m.end()
    if (params := m['sgr']) is not None:
      style = apply_sgr(style, params)
    elif (el := m['el']) is not None:
      if el != '1': fill = style.bg # Mode 1 erases from the start of the line to the cursor; ignore it.
      #^ Terminals erase with the background color regardless of inversion.
    elif m['cr']:
      runs.clear()
      fill = None
  if pos < len(body): _add_run(runs, style, body[pos:])
  children:list[Span|str] = []
  for run_style, text in runs:
    text = text.translate(control_table)
    if not text: continue
    if run_style.hidden and concealed != 'hide':
      if concealed == 'strip': continue
      children.append(replace(run_style, hidden=False).span(text, 'sgr-concealed'))
    else:
      children.append(run_style.span(text))
  line_classes = ['sgr-line']
  if fill is not None:
    children.append(Span(attrs_by_ref=SgrStyle(bg=fill).attrs('sgr-fill')))
    line_classes.append('sgr-filled')
  if newline:
    if children and isinstance(children[-1], str): children[-1] += '\n'
    else: children.append('\n')
  return Span(cl=line_classes, _=children), style


def _add_run(runs:list[tuple[SgrStyle,str]], style:SgrStyle, text:str) -> None:
  'Append a run, merging it with the previous run if the styles match.'
  if runs and runs[-1][0] == style: runs[-1] = (style, runs[-1][1] + text)
  else: runs.append((style, text))


def _apply_code(style:SgrStyle, code:int) -> SgrStyle:
  if code == 0: return default_style
  if 30 <= code <= 37: return replace(style, fg=code - 30)
  if 40 <= code <= 47: return replace(style, bg=code - 40)
  if 90 <= code <= 97: return replace(style, fg=code - 90 + 8)
  if 100 <= code <= 107: return replace(style, bg=code - 100 + 8)
  if changes := _code_changes.get(code): return replace(style, **changes) # type: ignore[arg-type]
  return style


def _apply_subparams(style:SgrStyle, subparams:list[int]) -> SgrStyle:
  code, *rest = subparams
  if code == 4: # Underline style: 0 is off; other values select single, double, curly, etc.
    return replace(style, underline=(not rest or rest[0] != 0))
  if code in (38, 48, 58):
    if rest[:1] == [2] and len(rest) >= 5: rest = [2, *rest[2:5]] # Drop the color space ID in `38:2:id:r:g:b`.
    color, consumed = _parse_extended_color(rest)
    if consumed == 0: return style
    return _set_extended_color(style, code, color)
  return _apply_code(style, code)


def _parse_extended_color(fields:list[int]) -> tuple[SgrColor,int]:
  '''
  Parse the fields following an extended color code (38, 48 or 58).
  Return the color and the number of fields consumed, or zero consumed if the fields are malformed.
  '''
  match fields:
    case [5, idx, *_]: return (_palette_color(idx), 2)
    case [2, r, g, b, *_]:
      if max(r, g, b) > 255: return (None, 4)
      return (f'#{r:02x}{g:02x}{b:02x}', 4)
    case _: return (None, 0)


def _set_extended_color(style:SgrStyle, code:int, color:SgrColor) -> SgrStyle:
  if color is None: return style # Out of range.
  if code == 38: return replace(style, fg=color)
  if code == 48: return replace(style, bg=color)
  return style # 58: underline color is not supported.


def _palette_color(idx:int) -> SgrColor:
  'Convert a 256-color palette index into an `SgrColor`.'
  if idx < 16: return idx
  if idx < 232: # 6x6x6 color cube.
    idx -= 16
    r, g, b = (_cube_levels[(idx // d) % 6] for d in (36, 6, 1))
    return f'#{r:02x}{g:02x}{b:02x}'
  if idx < 256: # Grayscale ramp.
    v = 8 + 10 * (idx - 232)
    return f'#{v:02x}{v:02x}{v:02x}'
  return None


_cube_levels = (0, 95, 135, 175, 215, 255)
