# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'''
Summarize Python modules for fast orientation.

For each module the summary prints a header line naming the file, its dotted module name and its length,
then the module docstring, then one entry per definition in source order:
* The source lines of the definition header, including every decorator and multi-line signature, each prefixed with its line number.
* The docstring source, including quotes and indentation, with line numbers.
Module-level and class-level assignments are shown by their first source line.
Assignments, annotated declarations and type aliases may have an attribute docstring: a literal string expression
as the next statement in the same block, on a subsequent line. Comments and blank lines may intervene.
The docstring documents the whole assignment, including all names in chained or unpacking assignments.
Consecutive literal-string statements extend any docstring as additional paragraphs. Each string is cleaned independently.
Attribute docstrings follow `-docs` and are included in selected `-full` output.
By default a class is followed by a `members:` line counting its methods, nested classes and class-level assignments;
`-members` lists them beneath the class instead, as does selecting the class. Functions nested inside functions are never shown.
Expanded classes also show documented direct instance-attribute assignments in `__init__`, beneath its header.
The receiver is the first positional parameter. Attributes inside compound statements are omitted.
Selectors use `Class.attribute`; selecting `Class.__init__` includes its documented attributes.
Repeated declarations remain separate entries in source order and in member counts.
`-public` filters attribute names independently of the constructor name; `-no-assigns` hides these entries.

Numbered lines preserve source text and positions, with the Unicode ellipsis marking the tool's own elisions:
* A multi-line assignment shows its first line followed by ` …`.
* A body that begins on the header line is clipped after the colon, followed by ` …`.
  A header-line docstring is kept, as is a body that is just `...` or `pass`, since those lines are complete.
* A docstring summary shows the first block of the docstring, up to its first blank line, as a quoted literal,
  followed by `…` when more content follows. The blank line is the author's control over what the summary reveals.
Because `…` is not a Python token, these markers are never confused with a literal `...` in the source.
Generated module headers and dependency annotations are unnumbered.
Blank lines separate files and items with discontiguous displayed source ranges; each header and its docstring stay together.
`-locs` prefixes each numbered line with `path:line: ` instead of the bare line number,
so that locations survive filtering with grep and are recognized by editors.
`-docs` selects how much of each docstring is shown:
* `default`: the module docstring in full, and the summary block of each definition docstring.
  The module prose supplies the leads; each definition shows its summary; selectors and `-full` pull the detail.
* `first`: summary blocks everywhere, for wide scans where even the module prose is too much.
* `full`: every docstring as source.
* `none`: no docstrings.
Docstrings on definition header lines remain visible with any mode.

A target is a file, a directory, or a dotted module name, optionally followed by `:` and a comma-separated list of selectors.
Directory and dotted module targets prefer `.pyi` interfaces over paired `.py` implementations.
Explicit file paths select exactly that file. Headers and `-locs` identify the selected source, including its suffix.
`-uses` on an interface reports references in its declarations, not its implementation.

Directory and package targets omit `.ut.py` unit test files unless `-include-utests` is given.
A selector is a definition name, a dotted qualified name such as `Class.method`, or a glob pattern over either.
Selecting a class includes its members; selecting a member also prints the enclosing class header for context.
When selectors are given for a directory or package, files in which nothing matches are omitted entirely.
A selector that matches nothing across all of a target's files is an error.

`-full` prints the complete source of the selected definitions, decorators included, instead of the summary.
Without selectors it prints the whole module with line numbers.

`-uses` appends a `uses:` line to each listed definition, methods included, naming the modules and symbols it references,
as analyzed by `pithy.python.deps`. Callers are not shown here; query them with `pithy.python.deps -dependents`.

Dotted targets resolve statically through the running Python environment; see `pithy.python.package.resolve_module_installed`.
'''

from ast import (AnnAssign, Assign, AsyncFunctionDef, Attribute, ClassDef, Constant, Expr, FunctionDef, get_docstring,
  get_source_segment, If, List, Module, Name, parse as ast_parse, Pass, stmt as ast_stmt, Try, TryStar, Tuple, TypeAlias, With)
from fnmatch import fnmatchcase
from inspect import cleandoc
from io import StringIO
from sys import exit, stderr
from tokenize import COMMENT, DEDENT, generate_tokens, INDENT, NEWLINE, NL, OP, STRING
from typing import Iterator, Literal, NamedTuple

from ..cmdparse import Cmd, flag, opt, pos
from ..fs import path_rel_to_current_or_abs
from .ast_utils import fmt_syntax_error
from .deps import DepGraph, DepsError, fmt_deps
from .package import module_name_for_path, resolve_spec_paths, safe_path_help, SpecResolutionError, target_resolution_help


_context_keywords_ = ['api', 'ast', 'code navigation', 'decorators', 'definitions', 'docstring', 'inspect', 'line numbers',
  'outline', 'overview', 'pyi', 'signature', 'source', 'source browsing', 'stubs', 'tokenize']


type DocsMode = Literal['default','first','full','none']
type Def = FunctionDef|AsyncFunctionDef|ClassDef
type Assignment = Assign|AnnAssign|TypeAlias
type Member = Def|Assignment

ellipsis = '…' # The Unicode ellipsis marks elisions; unlike `...` it is never a Python token.


class HeaderRange(NamedTuple):
  'The inclusive line range of a definition header, and the column of the colon that ends its signature.'
  start:int
  end:int
  colon_col:int


class SummarizeCmd(Cmd):
  '''
  Summarize Python modules: the line-numbered header and docstring of every definition.
  A target is a file, directory or dotted module name, optionally followed by `:` and comma-separated selectors,
  e.g. `pithy.iterable:first_el,chunk*` or `pkg/mod.py:Cls.method`.
  Definition headers and docstrings are shown as line-numbered source.
  Directory and dotted targets prefer .pyi interfaces. Explicit files select exactly that source;
  headers and -locs retain its .py or .pyi suffix so documentation can be edited at its origin.
  The Unicode ellipsis `…` marks content elided by the tool; unlike `...`, it is not a Python token.
  '''

  help_addenda = (target_resolution_help, safe_path_help)

  targets:list[str] = pos(doc='File paths, directories, or dotted module names, each with optional `:selectors`.')
  safe_path:bool = flag('-P', doc='Use safe-path target resolution.')
  full:bool = flag(doc='Print the complete source of the selected definitions, or the whole module, instead of a summary.')
  docs:DocsMode = opt(default='default',
    doc='Docstrings: default (full module docstring, summary block per definition), first (summary blocks only), full, or none.')
  public:bool = flag(doc='Omit definitions whose names begin with an underscore.')
  assigns:bool = flag(default=True, doc='Show module and class level assignments; `-no-assigns` omits them.')
  members:bool = flag(doc='Show class members: methods, nested classes and class-level assignments. Selected classes always show them.')
  locs:bool = flag(doc='Prefix numbered lines with `path:line: ` so that locations survive grep filtering.')
  include_utests:bool = flag(doc='Include `.ut.py` unit test files when walking directories and packages.')
  uses:bool = flag(doc='Append a `uses:` line to each listed definition, naming the modules and symbols it references.\n'
    'The analysis is static and has the limitations described in `pithy.python.deps -h`.')


  def run(self) -> None:
    ok = True
    printed_file = False
    for spec in self.targets:
      target, _, sel_text = spec.rpartition(':')
      if not target: target, sel_text = sel_text, ''
      selectors = [s for s in sel_text.split(',') if s]
      try: paths = resolve_spec_paths(target, safe_path=self.safe_path, include_utests=self.include_utests,
        prefer_stubs=True)
      except SpecResolutionError as e: exit(f'pithy.python.summarize error: {e}')
      unmatched_all = set(selectors) # Selectors that match in none of the files.
      for path in paths:
        try: summary = ModuleSummary.from_path(path, locs=self.locs)
        except SyntaxError as e:
          print(f'pithy.python.summarize error: {fmt_syntax_error(path, e)}', file=stderr)
          ok = False
          continue
        if selectors:
          unmatched = summary.check_selectors(selectors)
          unmatched_all.intersection_update(unmatched)
          if len(paths) > 1 and len(unmatched) == len(selectors): continue # Omit files where nothing matches.
        if printed_file: print()
        printed_file = True
        if self.full: summary.print_full(selectors, public=self.public)
        else:
          uses = None
          if self.uses:
            # Analyze each file independently: unrelated paths can have the same dotted module name.
            graph = DepGraph(safe_path=self.safe_path, include_pairs=False)
            graph.add_file(path)
            try: uses = {sym: fmt_deps(graph, summary.name, deps) for sym, deps in graph.symbol_deps(summary.name).items() if deps}
            except DepsError as e:
              print(f'pithy.python.summarize error: {e}', file=stderr)
              ok = False
          summary.print_summary(selectors, docs=self.docs, public=self.public, assigns=self.assigns, members=self.members,
            uses=uses)
      if unmatched_all:
        desc = paths[0] if len(paths) == 1 else f'{target} ({len(paths)} files)'
        print(f'pithy.python.summarize error: {desc}: no definition matches {[s for s in selectors if s in unmatched_all]!r}.',
          file=stderr)
        ok = False
    if not ok: exit(1)


def main() -> None: SummarizeCmd.main()


class ModuleSummary:
  '''
  A parsed module and its source lines, with methods to print summary and full views of its definitions.
  `locs` selects the `path:line: ` prefix for numbered lines instead of the bare right-aligned line number.
  '''

  def __init__(self, path:str, text:str, *, locs:bool=False) -> None:
    self.path = path_rel_to_current_or_abs(path)
    self.locs = locs
    self.name = module_name_for_path(path)[0]
    self.text = text
    self.lines = text.split('\n')
    if self.lines[-1] == '': self.lines.pop()
    self.tree = ast_parse(text, filename=path)
    self.width = len(str(len(self.lines)))
    self.header_ranges = definition_header_ranges(text)
    self.assignment_docs = assignment_docstrings(self.tree.body)
    self.last_printed_line = 0


  @classmethod
  def from_path(cls, path:str, *, locs:bool=False) -> 'ModuleSummary':
    with open(path) as f: text = f.read()
    return cls(path, text, locs=locs)


  def print_summary(self, selectors:list[str], *, docs:DocsMode, public:bool, assigns:bool, members:bool=False,
   uses:dict[str,str]|None=None) -> None:
    '''
    Print the summary of the selected definitions.
    Class members are listed when `members` is set or when selectors are given, since a selected class implies its members;
    otherwise each class shows a `members:` line counting them.
    `uses` optionally maps top-level symbol names to preformatted dependency text, printed after each docstring.
    '''
    self.last_printed_line = 0
    print(f'{self.path}: {self.name}, {len(self.lines)} lines.')
    if not selectors: self.print_doc(self.tree, mode=docs)
    expand = members or bool(selectors)
    for member, qualname, selected in self.walk(self.tree.body, '', selectors, public=public, assigns=assigns, members=expand):
      self.separate_item(self.full_range(member)[0])
      if selected:
        if isinstance(member, (FunctionDef, AsyncFunctionDef, ClassDef)):
          self.print_header(member)
          self.print_doc(member, mode=docs)
          note_indent = ' ' * (len(self.prefix(member.lineno)) + member.col_offset + 2)
          if isinstance(member, ClassDef) and not expand and (counts := self.member_counts(member, public=public, assigns=assigns)):
            print(f'{note_indent}members: {counts}')
          if uses and (text := uses.get(qualname)):
            print(f'{note_indent}uses: {text}')
        else:
          self.print_assign(member)
          self.print_doc(member, mode=docs)
      elif isinstance(member, (ClassDef, FunctionDef, AsyncFunctionDef)): # Enclosing definitions provide context.
        self.print_header(member)


  def print_full(self, selectors:list[str], *, public:bool) -> None:
    self.last_printed_line = 0
    print(f'{self.path}: {self.name}, {len(self.lines)} lines.')
    if not selectors:
      self.print_lines((1, len(self.lines)))
      return
    printed_through = 0
    for member, qualname, selected in self.walk(self.tree.body, '', selectors, public=public, assigns=True):
      if selected: start, end = self.full_range(member)
      elif isinstance(member, (ClassDef, FunctionDef, AsyncFunctionDef)): start, end = self.header_range(member)
      else: continue
      # A selected class already includes its descendants; overlapping selectors must not repeat source lines.
      start = max(start, printed_through + 1)
      if start <= end: self.separate_item(start)
      self.print_lines((start, end))
      printed_through = max(printed_through, end)


  def walk(self, body:list[ast_stmt], prefix:str, selectors:list[str], *, public:bool, assigns:bool, members:bool=True,
   in_class:bool=False) -> Iterator[tuple[Member,str,bool]]:
    '''
    Yield (member, qualname, selected) for each definition and assignment, in source order.
    A selected class is yielded, and if `members` is set all of its members are yielded as selected.
    Unselected classes and constructors are yielded as context only when they contain selected members.
    Constructor attributes use their enclosing class prefix and are included only when documented.
    '''
    for stmt in body:
      if isinstance(stmt, (If, Try, TryStar, With)): # Conditional definitions are summarized in place.
        for sub_body in sub_bodies(stmt):
          yield from self.walk(sub_body, prefix, selectors, public=public, assigns=assigns, members=members, in_class=in_class)
        continue
      names = member_names(stmt)
      if not names: continue
      if in_class and isinstance(stmt, (FunctionDef, AsyncFunctionDef)) and stmt.name == '__init__':
        qualname = prefix + stmt.name
        selected = not (public and stmt.name.startswith('_')) and is_selected(qualname, stmt.name, selectors)
        attributes:list[tuple[Member,str,bool]] = []
        if assigns:
          for assignment, attr_names in self.constructor_attributes(stmt):
            visible = [n for n in attr_names if not public or not n.startswith('_')]
            if visible and (selected or any(is_selected(prefix + n, n, selectors) for n in visible)):
              attributes.append((assignment, prefix + visible[0], True))
        if selected or attributes:
          yield stmt, qualname, selected
          yield from attributes
        continue
      if public and all(n.startswith('_') for n in names): continue
      if isinstance(stmt, ClassDef):
        qualname = prefix + stmt.name
        if is_selected(qualname, stmt.name, selectors):
          yield stmt, qualname, True
          if members: yield from self.walk(stmt.body, qualname + '.', [], public=public, assigns=assigns, in_class=True)
        else:
          inner = list(self.walk(stmt.body, qualname + '.', selectors, public=public, assigns=assigns, in_class=True))
          if inner:
            yield stmt, qualname, False
            yield from inner
        continue
      if not isinstance(stmt, (FunctionDef, AsyncFunctionDef)):
        if not assigns: continue
      assert isinstance(stmt, (FunctionDef, AsyncFunctionDef, Assign, AnnAssign, TypeAlias))
      if any(is_selected(prefix + n, n, selectors) for n in names):
        yield stmt, prefix + names[0], True


  def constructor_attributes(self, node:FunctionDef|AsyncFunctionDef) -> Iterator[tuple[Assignment,list[str]]]:
    'Yield documented direct assignments to attributes of the constructor receiver, without merging repeated names.'
    params = [*node.args.posonlyargs, *node.args.args]
    if not params: return
    receiver = params[0].arg
    for stmt in node.body:
      if not isinstance(stmt, (Assign, AnnAssign)) or stmt not in self.assignment_docs: continue
      targets = stmt.targets if isinstance(stmt, Assign) else [stmt.target]
      names:list[str] = []
      for target in targets:
        els = target.elts if isinstance(target, (Tuple, List)) else [target]
        names.extend(el.attr for el in els
          if isinstance(el, Attribute) and isinstance(el.value, Name) and el.value.id == receiver)
      if names: yield stmt, names


  def member_counts(self, node:ClassDef, *, public:bool, assigns:bool) -> str:
    '''
    Describe the direct members of a class that `-members` would list, e.g. `3 methods, 1 class, 2 attributes`.
    Empty if the class has no listed members.
    '''
    kinds = (('method', 'methods'), ('class', 'classes'), ('attribute', 'attributes'))
    counts = [0, 0, 0]
    for member, _, selected in self.walk(node.body, '', [], public=public, assigns=assigns, members=False, in_class=True):
      if not selected: continue
      if isinstance(member, (FunctionDef, AsyncFunctionDef)): counts[0] += 1
      elif isinstance(member, ClassDef): counts[1] += 1
      else: counts[2] += 1
    return ', '.join(f'{n} {plural if n > 1 else singular}' for (singular, plural), n in zip(kinds, counts) if n)


  def check_selectors(self, selectors:list[str]) -> list[str]:
    'Return the selectors that match no definition in the module.'
    qualnames:set[tuple[str,str]] = set()
    def collect(body:list[ast_stmt], prefix:str) -> None:
      for stmt in body:
        if isinstance(stmt, (If, Try, TryStar, With)):
          for sub_body in sub_bodies(stmt): collect(sub_body, prefix)
          continue
        for n in member_names(stmt): qualnames.add((prefix + n, n))
        if isinstance(stmt, ClassDef): collect(stmt.body, prefix + stmt.name + '.')
        elif prefix and isinstance(stmt, (FunctionDef, AsyncFunctionDef)) and stmt.name == '__init__':
          for _, names in self.constructor_attributes(stmt):
            for n in names: qualnames.add((prefix + n, n))
    collect(self.tree.body, '')
    return [s for s in selectors if not any(is_selected(q, n, [s]) for q, n in qualnames)]


  def header_range(self, node:Def) -> tuple[int,int]:
    'The inclusive line range of a definition header: from its first decorator through the line that ends the signature.'
    r = self.header_ranges[node.lineno]
    return r.start, r.end


  def full_range(self, node:Member) -> tuple[int,int]:
    'The inclusive line range of a definition or assignment, including decorators and attribute docstrings.'
    start = node.lineno
    if isinstance(node, (FunctionDef, AsyncFunctionDef, ClassDef)):
      start = self.header_range(node)[0]
    end_node:Member|Expr = node
    if isinstance(node, (Assign, AnnAssign, TypeAlias)) and (docs := self.assignment_docs.get(node)):
      end_node = docs[-1]
    return start, end_node.end_lineno or end_node.lineno


  def prefix(self, lineno:int) -> str:
    'The prefix of a numbered output line: `path:line: ` with `locs`, else the right-aligned line number.'
    if self.locs: return f'{self.path}:{lineno}: '
    return f'{lineno:>{self.width}}: '


  def separate_item(self, start:int) -> None:
    'Separate items whose displayed source lines are not contiguous.'
    if self.last_printed_line and start > self.last_printed_line + 1: print()


  def print_line(self, lineno:int, text:str) -> None:
    'Print a numbered source line and remember its position for item separation.'
    print(f'{self.prefix(lineno)}{text}')
    self.last_printed_line = lineno


  def print_lines(self, line_range:tuple[int,int]) -> None:
    'Print the inclusive 1-based range of source lines, each prefixed with its line number.'
    start, end = line_range
    for lineno in range(start, end + 1):
      self.print_line(lineno, self.lines[lineno-1])


  def print_header(self, node:Def) -> None:
    '''
    Print the header lines of a definition.
    A body that begins on the signature line is clipped after the colon and marked with an ellipsis,
    unless the line is already complete: a docstring, which remains visible in every docs mode,
    or a stub body consisting of just `...` or `pass`. A trailing comment is kept.
    '''
    start, end, colon_col = self.header_ranges[node.lineno]
    self.print_lines((start, end - 1))
    line = self.lines[end-1]
    rest = line[colon_col+1:].strip()
    if rest and not rest.startswith('#') and not is_complete_header_body(node, end):
      line = f'{line[:colon_col+1]} {ellipsis}'
    self.print_line(end, line)


  def print_assign(self, node:Assignment) -> None:
    'Print the first source line of an assignment, marking a multi-line statement with an ellipsis.'
    suffix = f' {ellipsis}' if node.end_lineno and node.end_lineno > node.lineno else ''
    self.print_line(node.lineno, f'{self.lines[node.lineno-1]}{suffix}')


  def print_doc(self, node:Module|Member, *, mode:DocsMode) -> None:
    '''
    Print the docstring of a module or definition according to `mode`.
    The `default` mode shows a module docstring in full and summarizes definition docstrings; `first` summarizes both.
    '''
    if mode == 'none': return
    if isinstance(node, (Assign, AnnAssign, TypeAlias)):
      doc_nodes = self.assignment_docs.get(node, [])
      header_end = node.lineno
    else:
      doc_nodes = consecutive_docstrings(node.body)
      header_end = 0 if isinstance(node, Module) else self.header_range(node)[1]
    if not doc_nodes: return
    parts:list[str] = []
    first_content:Expr|None = None
    for doc_node in doc_nodes:
      assert isinstance(doc_node.value, Constant) and isinstance(doc_node.value.value, str)
      part = cleandoc(doc_node.value.value)
      if part.strip():
        parts.append(part)
        if first_content is None: first_content = doc_node
    if mode == 'first' or (mode == 'default' and header_end):
      if first_content is None: return
      assert isinstance(first_content.value, Constant)
      lineno = self.first_doc_line(first_content.value)
      if lineno is None or lineno <= header_end: return
      self.print_doc_summary('\n\n'.join(parts), lineno, first_content.end_lineno or lineno,
        indent=' ' * first_content.col_offset)
      return
    for doc_node in doc_nodes:
      self.print_lines((max(doc_node.lineno, header_end + 1), doc_node.end_lineno or doc_node.lineno))


  def print_doc_summary(self, doc:str, lineno:int, end:int, *, indent:str) -> None:
    '''
    Print the first block of a cleaned docstring as a quoted literal, with `…` appended when more content follows.
    A one-line block is shown as its repr. A multi-line block is shown in triple quotes, one numbered line per line,
    when the source spans enough lines from `lineno` to `end`; otherwise, as with escaped newlines, it falls back to the repr.
    '''
    lines = doc.split('\n')
    block_len = next((i for i, line in enumerate(lines) if not line.strip()), len(lines))
    block = lines[:block_len]
    more = ellipsis if any(line.strip() for line in lines[block_len:]) else ''
    if len(block) == 1 or end - lineno + 1 < len(block):
      self.print_line(lineno, f'{indent}{repr(chr(10).join(block))}{more}')
      return
    for i, line in enumerate(block):
      open_q = "'''" if i == 0 else ''
      close_q = f"'''{more}" if i == len(block) - 1 else ''
      self.print_line(lineno + i, f'{indent}{open_q}{line}{close_q}')


  def first_doc_line(self, value:Constant) -> int|None:
    'Locate the source line of the first nonblank content line of a docstring literal, without decoding escapes.'
    source = get_source_segment(self.text, value)
    assert source is not None
    # Parentheses allow adjacent literals on separate lines, including their original indentation.
    for token in generate_tokens(StringIO('(' + source + ')').readline):
      if token.type != STRING: continue
      literal = token.string.lstrip('rRuU')
      quote = literal[:3] if literal.startswith(('"""', "'''")) else literal[:1]
      for offset, line in enumerate(literal[len(quote):-len(quote)].split('\n')):
        if line.strip(): return value.lineno + token.start[0] - 1 + offset
    return None


def assignment_docstrings(body:list[ast_stmt]) -> dict[Assignment,list[Expr]]:
  'Associate assignments with following literal strings in module, class and constructor bodies.'
  docs:dict[Assignment,list[Expr]] = {}
  for idx, stmt in enumerate(body):
    if isinstance(stmt, ClassDef) or isinstance(stmt, (FunctionDef, AsyncFunctionDef)) and stmt.name == '__init__':
      docs.update(assignment_docstrings(stmt.body))
    elif isinstance(stmt, (If, Try, TryStar, With)):
      for sub_body in sub_bodies(stmt): docs.update(assignment_docstrings(sub_body))
    elif isinstance(stmt, (Assign, AnnAssign, TypeAlias)) and idx + 1 < len(body):
      following = body[idx + 1]
      if (isinstance(following, Expr) and isinstance(following.value, Constant)
       and isinstance(following.value.value, str) and following.lineno > (stmt.end_lineno or stmt.lineno)):
        docs[stmt] = consecutive_docstrings(body[idx + 1:])
  return docs


def consecutive_docstrings(body:list[ast_stmt]) -> list[Expr]:
  'Collect leading literal-string statements, stopping at the first other statement.'
  docs:list[Expr] = []
  for stmt in body:
    if not (isinstance(stmt, Expr) and isinstance(stmt.value, Constant) and isinstance(stmt.value.value, str)): break
    docs.append(stmt)
  return docs


def is_complete_header_body(node:Def, header_end:int) -> bool:
  'True if the body on the header line needs no elision: it is the docstring, or the whole body is a `...` or `pass` stub.'
  first = node.body[0]
  if first.lineno != header_end: return False
  if get_docstring(node) is not None: return True
  if len(node.body) != 1: return False
  if isinstance(first, Pass): return True
  return isinstance(first, Expr) and isinstance(first.value, Constant) and first.value.value is ...


def definition_header_ranges(text:str) -> dict[int,HeaderRange]:
  'Map each definition line to its header range, including decorators and ending at the signature colon.'
  ranges:dict[int,HeaderRange] = {}
  tokens = generate_tokens(StringIO(text).readline)
  statement_start = True
  decorator_start = 0
  for token in tokens:
    if token.type in (COMMENT, NL, INDENT, DEDENT): continue
    if token.type == NEWLINE:
      statement_start = True
      continue
    if not statement_start: continue
    statement_start = False
    if token.string == '@':
      if not decorator_start: decorator_start = token.start[0]
      continue
    lineno = token.start[0]
    start = decorator_start or lineno
    decorator_start = 0
    if token.string == 'async': token = next(tokens)
    if token.string not in ('def', 'class'): continue
    depth = 0
    for token in tokens:
      if token.type != OP: continue
      if token.string in ('(', '[', '{'): depth += 1
      elif token.string in (')', ']', '}'): depth -= 1
      elif token.string == ':' and depth == 0:
        ranges[lineno] = HeaderRange(start, token.start[0], token.start[1])
        break
  return ranges


def sub_bodies(stmt:If|Try|TryStar|With) -> list[list[ast_stmt]]:
  if isinstance(stmt, If): return [stmt.body, stmt.orelse]
  if isinstance(stmt, With): return [stmt.body]
  return [stmt.body, *(h.body for h in stmt.handlers), stmt.orelse, stmt.finalbody]


def member_names(stmt:ast_stmt) -> list[str]:
  'The names bound by a definition or a simple assignment statement; empty for other statements.'
  if isinstance(stmt, (FunctionDef, AsyncFunctionDef, ClassDef)): return [stmt.name]
  if isinstance(stmt, TypeAlias): return [stmt.name.id]
  if isinstance(stmt, AnnAssign): return [stmt.target.id] if isinstance(stmt.target, Name) else []
  if isinstance(stmt, Assign):
    names:list[str] = []
    for target in stmt.targets:
      els = target.elts if isinstance(target, (Tuple, List)) else [target]
      names.extend(el.id for el in els if isinstance(el, Name))
    return names
  return []


def is_selected(qualname:str, name:str, selectors:list[str]) -> bool:
  'Whether a definition matches any selector; an empty selector list selects everything.'
  if not selectors: return True
  return any(fnmatchcase(qualname, s) or fnmatchcase(name, s) for s in selectors)


if __name__ == '__main__': main()
