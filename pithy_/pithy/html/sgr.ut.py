# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from typing import Literal

from pithy.html import Samp, Span
from pithy.html.sgr import apply_sgr, default_style, sgr_css, sgr_pre, SgrStyle
from pithy.markup import MuChild
from utest import utest


def esc(params:str) -> str: return f'\x1b[{params}m'


def lines(text:str) -> list[MuChild]:
  'The line spans produced by `sgr_pre`.'
  return sgr_pre(text).pick(Samp)._


def runs(text:str, control_chars:Literal['replace','strip']='replace', concealed:Literal['reveal','strip','hide']='reveal'
 ) -> list[MuChild]:
  'The children of the single line produced by `sgr_pre`.'
  [line] = sgr_pre(text, control_chars=control_chars, concealed=concealed).pick(Samp)._
  assert isinstance(line, Span)
  return line._


def line(*children:Span|str, filled:bool=False) -> Span:
  return Span(cl=['sgr-line', 'sgr-filled'] if filled else ['sgr-line'], _=list(children))


# Plain text.
utest([], lines, '')
utest(['plain'], runs, 'plain')

# Basic attributes and reset.
utest([Span(cl=['sgr-bold'], _=['b']), ' plain'], runs, f'{esc("1")}b{esc("0")} plain')
utest([Span(cl=['sgr-bold'], _=['b']), ' plain'], runs, f'{esc("1")}b{esc("")} plain')
utest([Span(cl=['sgr-fg-1'], _=['red'])], runs, f'{esc("31")}red{esc("39")}')

# Combined codes in a single sequence, and attribute-specific resets.
utest([
  Span(cl=['sgr-bold', 'sgr-underline', 'sgr-fg-2', 'sgr-bg-4'], _=['a']),
  Span(cl=['sgr-underline', 'sgr-fg-2', 'sgr-bg-4'], _=['b']),
  Span(cl=['sgr-underline', 'sgr-bg-4'], _=['c']),
  ], runs, f'{esc("1;4;32;44")}a{esc("22")}b{esc("39")}c')

# Bright colors.
utest([Span(cl=['sgr-fg-9', 'sgr-bg-15'], _=['x'])], runs, f'{esc("91;107")}x')

# Redundant sequences do not split runs.
utest([Span(cl=['sgr-bold'], _=['ab'])], runs, f'{esc("1")}a{esc("1")}b')

# Non-SGR escape sequences are removed.
utest(['ab', Span(cl=['sgr-fg-1'], _=['c'])], runs, f'a\x1b[2Kb\x1b]0;title\x07{esc("31")}\x1b(Bc')

# Inversion swaps colors.
utest([Span(cl=['sgr-invert', 'sgr-fg-4', 'sgr-bg-1'], _=['x'])], runs, f'{esc("31;44;7")}x')
utest([Span(cl=['sgr-invert'], _=['x'])], runs, f'{esc("7")}x')

# Extended colors.
utest(SgrStyle(fg=3), apply_sgr, default_style, '38;5;3')
utest(SgrStyle(fg='#ff0000'), apply_sgr, default_style, '38;5;196')
utest(SgrStyle(bg='#080808'), apply_sgr, default_style, '48;5;232')
utest(SgrStyle(fg='#0a141e', bold=True), apply_sgr, default_style, '38;2;10;20;30;1')
utest(SgrStyle(fg='#0a141e'), apply_sgr, default_style, '38:2::10:20:30')
utest(SgrStyle(fg='#0a141e'), apply_sgr, default_style, '38:2:10:20:30')
utest(SgrStyle(bg='#5f87af'), apply_sgr, default_style, '48:5:67')
utest(SgrStyle(bold=True), apply_sgr, default_style, '58;5;1;1') # Underline color is consumed and ignored.
utest(default_style, apply_sgr, default_style, '38;9;1') # Malformed extended color stops processing.
utest(SgrStyle(underline=True), apply_sgr, default_style, '4:3')
utest(default_style, apply_sgr, SgrStyle(underline=True), '4:0')
utest([Span(style='color: #ff0000', _=['x'])], runs, f'{esc("38;5;196")}x')

# Unknown codes are ignored.
utest(SgrStyle(bold=True), apply_sgr, default_style, '1;999')

# Sequences with overlong parameters are ignored entirely.
utest(default_style, apply_sgr, default_style, '1;31;00001')
utest(SgrStyle(bold=True), apply_sgr, SgrStyle(bold=True), '0;' + '1' * 5000)
utest(SgrStyle(fg=1), apply_sgr, default_style, '0031')

# Lines; the graphic state carries across lines, and each line keeps its newline.
utest([line('a\n'), line('\n'), line('b')], lines, 'a\n\nb')
utest([line('a\n')], lines, 'a\n')
utest([line(Span(cl=['sgr-bold'], _=['a']), '\n'), line(Span(cl=['sgr-bold'], _=['b']))], lines, f'{esc("1")}a\nb')

# Erase-line with a background color fills the rest of the line.
bg4 = Span(cl=['sgr-bg-4'], _=['a'])
fill4 = Span(cl=['sgr-fill', 'sgr-bg-4'])
utest([line(bg4, fill4, '\n', filled=True), line('b')], lines, f'{esc("44")}a\x1b[K{esc("0")}\nb')
utest([line(bg4, fill4, filled=True)], lines, f'{esc("44")}a\x1b[0K')
utest([line(bg4, fill4, filled=True)], lines, f'{esc("44")}a\x1b[2K')
utest([line(bg4)], lines, f'{esc("44")}a\x1b[1K') # Erasing to the left is ignored.
utest([line(bg4)], lines, f'{esc("44")}a\x1b[K{esc("49")}\x1b[K') # A later default-background erase cancels the fill.
utest([line(Span(cl=['sgr-fill'], style='background-color: #ff0000'), filled=True)], lines, f'{esc("48;5;196")}\x1b[K')
utest([line(Span(cl=['sgr-invert', 'sgr-fg-4'], _=['a']), fill4, filled=True)], lines, f'{esc("44;7")}a\x1b[K')
#^ The fill uses the background color without inversion.

# Carriage returns discard the text written so far on the line; CRLF is a plain line ending.
utest([line('100%\n'), line('b')], lines, '10%\r50%\r100%\nb')
utest([line(Span(cl=['sgr-fg-1'], _=['b']))], lines, f'{esc("31")}a\rb') # The style persists across the return.
utest([line(bg4, fill4, filled=True)], lines, f'{esc("44")}x\x1b[K\ra\x1b[K')
utest([line('a')], lines, f'{esc("44")}x\x1b[K{esc("0")}\ra') # The return discards the earlier fill.
utest([line('a\n'), line('b\n')], lines, 'a\r\nb\r\n')

# Control characters are replaced with pictures by default, or stripped; tabs are preserved.
utest(['a\u2400b\u2407\tc\u2421!'], runs, 'a\x00b\x07\tc\x7f!')
utest(['\u241b[31m', Span(cl=['sgr-bold'], _=['\u241b\u2401'])], runs, f'\x9b31m{esc("1")}\x1b\x01')
utest(['ab\tc!'], runs, 'a\x00b\x07\tc\x7f!', control_chars='strip')
utest(['a'], runs, f'a{esc("1")}\x07', control_chars='strip') # A run that becomes empty is omitted.

# Bidirectional embedding, override and isolate characters are replaced or stripped; marks are left alone.
utest(['a\u27e8RLO\u27e9b\u27e8PDF\u27e9\u27e8FSI\u27e9c\u200f'], runs, 'a\u202eb\u202c\u2068c\u200f')
utest(['abc\u200f'], runs, 'a\u202eb\u202c\u2068c\u200f', control_chars='strip')

# Concealed text is revealed by default, or stripped, or hidden.
concealed_text = f'a{esc("8;31")}b{esc("28")}c'
utest(['a', Span(cl=['sgr-concealed', 'sgr-fg-1'], _=['b']), Span(cl=['sgr-fg-1'], _=['c'])], runs, concealed_text)
utest(['a', Span(cl=['sgr-fg-1'], _=['c'])], runs, concealed_text, concealed='strip')
utest(['a', Span(cl=['sgr-hidden', 'sgr-fg-1'], _=['b']), Span(cl=['sgr-fg-1'], _=['c'])], runs, concealed_text, concealed='hide')
utest(['a', Span(cl=['sgr-concealed'], _=['b'])], runs, f'a{esc("8")}b') # Revealed text with no other style still gets a span.

# Rendering.
utest("<pre class='sgr'><samp><span class='sgr-line'><span class='sgr-bold'>&lt;b></span>\n</span>"
  "<span class='sgr-line'><span class='sgr-bold'>c</span><span style='color: #ff0000'>x</span></span></samp></pre>\n",
  lambda text: sgr_pre(text).render_str(), f'{esc("1")}<b>\nc{esc("0;38;5;196")}x')


utest(True, str.__contains__, sgr_css, '.sgr-fg-1 { color: var(--sgr-1, #cd0000); }')
