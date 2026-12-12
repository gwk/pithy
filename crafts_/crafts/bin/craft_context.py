# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'''
`craft-context` sets up project context for coding agents.

# CTX/AGENTS/CLAUDE Markdown

The `instructions` subcommand generates AGENTS.md and CLAUDE.md files from other markdown files.
We do this because Claude Code supports `@` syntax file includes while others do not.

Each input is a file named CTX.md. For each one we generate two siblings:
* AGENTS.md, which contains the CTX.md text followed by the contents of each transitively imported file.
* CLAUDE.md, a symlink to CTX.md, because Claude Code expands the imports itself.

The AGENTS.md layout imitates the way Claude Code presents imports to the model.
Each imported file is appended as a block of the form:
```
Contents of ${path}:

${content}
```

Each `@path` token is kept but enclosed in a code span, which makes it inert.
Claude Code expands imports in any instructions file that it loads, including AGENTS.md.
A live token would load the imported file a second time, resolved against the directory of AGENTS.md instead of the importing file.

Import syntax is deliberately strict in an attempt to protect against discrepancies between parsers.

Importing a generated AGENTS.md is an error. Import the CTX.md source or one of the files that it imports instead.

# Skills

We also link both .claude/skills and .agents/skills to context/skills, so the same skills are available across platforms.
An empty context/skills gets a `.gitkeep` placeholder so that git can track the directory.

Commit the directory and both links instead of ignoring them.
Claude Code denies its sandboxed commands write access to .claude/skills, and to the directory that the link resolves to.
A sandboxed agent therefore cannot create these paths, for example when a precommit hook runs this tool in a fresh worktree.
When they are committed, every checkout already has them and this tool has nothing to write.

# Context Keywords

Modules can advertise topics with a top-level literal assignment:
```
_context_keywords_ = ['file locking', 'flock', 'process coordination']
```
The value must be a sorted list of unique strings, using Python's case-sensitive string ordering and equality.
Each keyword must contain at least one word character; blank or punctuation-only keywords are errors.
A keyword is a short phrase of at most three words separated by whitespace.

For arrays that wrap to multiple lines, the open and closing braces should be kept on the same lines as content to stay compact.

Modules can also declare a free-form status, which queries display next to results:
```
_context_status_ = 'obsolete'
```
The status must be a printable single-line string containing at least one word character.
Both variables are read with ast.literal_eval; modules are never imported or executed.

`craft-context index [paths...]` refreshes `context/index.json`.
`context/index.lock` is an advisory lock to prevent concurrent updates. Both files are build products and should be gitignored.

`craft-context validate [paths...]` checks syntax, metadata and paired documentation; see its CLI help.
Both .py and .pyi files are indexed and validated. Queries prefer .pyi over paired .py files and return the source path.
Docstrings remain in source for `pithy.python.summarize`; they are not searched as keywords.

`craft-context query [-root project] words...` searches the indexes of the project and of each project in `deps/`;
such dependencies are not searched recursively.
Queries warn about missing indexes for the project and for dependencies with a root-level CTX.md.

Dependencies under `deps/` are excluded from the project index; each dependency is indexed at its own root.
Paths are relative to the project root (`-root`, defaulting to the current directory).
Dependency symlinks are followed and duplicate project roots are searched once. Dependency discovery is not recursive.

Results are ranked together across all indexes.
Matching uses case-insensitive whole words, splitting punctuation and underscores into word boundaries.
The words of each module name also match, as if they were keywords (`__init__` and `__main__` modules use the package name).
All indexed modules can match by name, including modules without keywords or a status.
Quoted phrases and separate words behave identically.
Any matching word includes a module in the results; more distinct matching query words rank first.
'''

import json
import re
from ast import (AnnAssign, Assign, AST, AsyncFunctionDef, ClassDef, expr, FunctionDef, get_docstring, iter_child_nodes,
  literal_eval, Module, Name, parse as parse_ast)
from hashlib import sha256
from os import replace
from tempfile import TemporaryDirectory
from typing import Iterator, TypedDict

from pithy.advisory_lock import advisory_lock
from pithy.cmdparse import Cmd, opt, pos as cmd_pos, sub
from pithy.filestatus import file_stat, is_dir, is_file, is_link, path_exists
from pithy.fs import list_dir, make_dirs, make_link, real_path
from pithy.io import errL, outL
from pithy.lex import Lexer
from pithy.path import expand_home_dir, is_path_abs, Path, rel_path
from pithy.python.package import prefer_stub_paths, walk_module_paths
from tolkien import Source, Token


_context_keywords_ = ['agent instructions', 'ast.literal_eval', 'code discovery', 'coding agents', 'discovery', 'docstring',
  'keyword index', 'keywords', 'markdown imports', 'metadata', 'metadata validation', 'module search', 'pyi', 'shared skills']


ctx_name = 'CTX.md'
agents_name = 'AGENTS.md'
claude_name = 'CLAUDE.md'
skills_dir = 'context/skills'
skills_keep_name = '.gitkeep'
index_path = 'context/index.json'
index_lock_path = 'context/index.lock'
skills_link_dirs = ('.claude', '.agents')

max_import_depth = 4 # Claude Code documents a maximum of four hops.

generated_warning = f'<!-- Generated by craft-context from {ctx_name}. Do not edit; edit {ctx_name} and the files it imports. -->'


def main() -> None:
  CraftContext.main(prog='craft-context')


class CraftContext(Cmd):
  '''
  Configure a repository for agent-agnostic context files, skills, etc.

  Add this conventional rule to your justfile:
  ```
  ctx:
    craft-context all
  ```
  '''
  cmd:All|Instructions|Index|Query|Validate = sub()


class All(Cmd):
  'Build all project context.'
  paths:list[Path] = cmd_pos(default_factory=lambda: [Path('.')], doc=f'Project directories or {ctx_name} files.')


  def run(self) -> None:
    Instructions(paths=self.paths).run()
    roots = {path.parent if path.has_name and path.name == ctx_name else path for path in self.paths}
    for root in sorted(roots): Index(root=root).run()



class Instructions(Cmd):
  '''
  Build AGENTS.md and CLAUDE.md instructions and link cross-platform skills.

  Put agent instructions in CTX.md; AGENTS.md expands its imports and CLAUDE.md links to it.
  Put cross-platform skills in context/skills; this directory will be symlinked to both .agents/skills and .claude/skills.
  Commit the directory and the links; a sandboxed agent cannot create them.
  '''
  paths:list[Path] = cmd_pos(default_factory=lambda: [Path('.')],
    doc=f'Input {ctx_name} files, or directories to search for them.')


  def run(self) -> None:
    src_paths = find_src_paths(self.paths)
    roots = {path if is_dir(path, follow=True) else path.parent for path in self.paths}
    for root in sorted(roots):
      update_skills_links(root)
    for src in src_paths:
      process_path(src)



class Index(Cmd):
  '''
  Incrementally refresh the keyword index in context/index.json.

  Scan files and directories;
  skips hidden names, symlinks, virtual environments, `__pycache__`, `_build`, `_misc`, `deps`, `dist` and `node_modules` directories.
  '''
  paths:list[Path] = cmd_pos(default_factory=lambda: [Path('.')],
    doc='Python .py or .pyi files or directories, relative to the project root.')
  root:Path = opt(default=Path('.'), complete='dirs', doc='Project root; contains context/index.json.')


  def run(self) -> None:
    dest = self.root / index_path
    make_dirs(dest.parent)
    _, written = refresh_context_index(self.root, self.paths, command='index')
    outL(f'craft-context: {"wrote" if written else "up to date:"} {dest}')



class Validate(Cmd):
  '''
  Validate .py and .pyi syntax and context metadata without reading or writing the index.

  Also validate companions of explicitly selected files. Warn when .py documentation or context metadata is absent from
  or differs from its .pyi counterpart. Compare docstrings by qualified definition name, ignoring indentation differences;
  identical content and content found only in .pyi are allowed. Warnings do not fail validation.
  '''
  paths:list[Path] = cmd_pos(default_factory=lambda: [Path('.')],
    doc='Python .py or .pyi files or directories, relative to the project root.')
  root:Path = opt(default=Path('.'), complete='dirs', doc='Project root to validate.')


  def run(self) -> None:
    paths = [path if path.is_abs else self.root / path for path in self.paths]
    sources = list(walk_module_paths(*map(str, paths), exclude_dirs=scan_exclude_dirs, include_stubs=True))
    for source in list(sources):
      companion = source[:-1] if source.endswith('.pyi') else source + 'i'
      if is_file(companion, follow=True) and not is_link(companion): sources.append(companion)
    trees:dict[str,Module] = {}
    _, errors, _ = scan_context_files(self.root, list(map(Path, sources)), command='validate',
      prior={}, built_ns=0, trees=trees)
    if errors: exit(f'craft-context validate: {errors} source errors.')
    warn_interface_docs(trees)



class Query(Cmd):
  'Search the project and immediate deps/ keyword indexes, ranking modules by distinct matching words.'
  words:list[str] = cmd_pos(doc='Topic words or phrases; any matching word includes a result.')
  root:Path = opt(default=Path('.'), complete='dirs',
    doc='Project root; searches its context/index.json and deps/*/context/index.json.')


  def run(self) -> None:
    try:
      modules = load_project_context(self.root)
      results = query_context_modules(modules, self.words)
    except (OSError, ValueError) as e:
      exit(f'craft-context query: {e}')
    for _, path, status, keywords in results:
      status_text = f' ({status})' if status else ''
      keywords_text = f': {", ".join(keywords)}' if keywords else ''
      outL(f'{path}{status_text}{keywords_text}')
    if not results: outL('No matching modules.')



class ContextModule(TypedDict):
  path:str
  keywords:list[str]
  status:str


class FileRecord(TypedDict):
  size:int
  mtime_ns:int
  sha256:str
  keywords:list[str]
  status:str


class ContextIndex(TypedDict):
  version:int
  files:dict[str,FileRecord]


index_version = 2
scan_exclude_dirs = ('_build', '_misc', 'deps', 'dist', 'node_modules')


def scan_context_files(root:Path, paths:list[Path], *, command:str, prior:dict[str,FileRecord], built_ns:int,
 trees:dict[str,Module]|None=None
 ) -> tuple[dict[str,FileRecord],int,bool]:
  '''
  Fingerprint and extract keywords and status from the Python files under `paths`, keyed by path relative to `root`.
  A prior record is reused without reading the file when its size and mtime match and the mtime precedes `built_ns`;
  otherwise the file is hashed, and reparsed only if the hash changed.
  Return the records, the number of source errors (reported to stderr), and whether any file was read.
  When `trees` is supplied, parse every file and collect its AST for paired documentation validation.
  '''
  records:dict[str,FileRecord] = {}
  errors = 0
  read_any = False
  for path_str in walk_module_paths(*map(str, paths), exclude_dirs=scan_exclude_dirs, include_stubs=True):
    path = Path(path_str)
    rel = rel_path(path, root)
    stat = file_stat(path, follow=True)
    size, mtime_ns = stat.st_size, stat.st_mtime_ns
    record = prior.get(rel)
    if trees is None and record and record['size'] == size and record['mtime_ns'] == mtime_ns and mtime_ns < built_ns:
      records[rel] = record
      continue
    read_any = True
    with open(path, 'rb') as f: data = f.read()
    digest = sha256(data).hexdigest()
    if trees is None and record and record['sha256'] == digest:
      keywords, status = record['keywords'], record['status']
    else:
      try:
        tree = parse_ast(data, filename=path_str)
        keywords, status = extract_context_meta(tree)
        if trees is not None: trees[path_str] = tree
      except (SyntaxError, UnicodeError, ValueError) as e:
        errL(f'craft-context {command}: {path}: {e}')
        errors += 1
        continue
    records[rel] = FileRecord(size=size, mtime_ns=mtime_ns, sha256=digest, keywords=keywords, status=status)
  return records, errors, read_any


def refresh_context_index(root:Path, paths:list[Path], *, command:str) -> tuple[list[ContextModule],bool]:
  '''
  Refresh the records under `paths` in the index at `root` while holding an exclusive lock on context/index.lock.
  Prior records outside of `paths` are preserved; records under `paths` for files that no longer exist are dropped.
  Missing or invalid indexes are rebuilt. Source errors exit without writing.
  Return all indexed modules, relative to `root`, and whether the index was written.
  '''
  dest = root / index_path
  paths = [(path if path.is_abs else root / path).collapse_dotdot() for path in paths]
  with advisory_lock(str(root / index_lock_path), exclusive=True):
    try: index, built_ns = load_context_index(dest)
    except FileNotFoundError:
      index, built_ns = ContextIndex(version=index_version, files={}), 0
    except (UnicodeError, ValueError) as e:
      errL(f'craft-context: {dest}: {e}; rebuilding.')
      index, built_ns = ContextIndex(version=index_version, files={}), 0
    prior = index['files']
    records, errors, read_any = scan_context_files(root, paths, command=command, prior=prior, built_ns=built_ns)
    if errors: exit(f'craft-context {command}: {errors} source errors; index not written.')
    files = {rel: record for rel, record in prior.items() if not is_scanned_path(rel, root, paths)}
    files.update(records)
    files = dict(sorted(files.items()))
    written = read_any or files != prior
    if written: write_context_index(dest, ContextIndex(version=index_version, files=files))
  modules = [ContextModule(path=rel, keywords=files[rel]['keywords'], status=files[rel]['status'])
    for rel in prefer_stub_paths(files)]
  return modules, written


def is_scanned_path(rel:str, root:Path, paths:list[Path]) -> bool:
  'Return whether the root-relative path `rel` is one of the scanned `paths` or lies under a scanned directory.'
  for path in paths:
    scanned = rel_path(path, root)
    if scanned == '.' or rel == scanned or rel.startswith(scanned + '/'): return True
  return False


def write_context_index(dest:Path, index:ContextIndex) -> None:
  'Write the index atomically via a temporary file in the destination directory.'
  with TemporaryDirectory(prefix='.index-', dir=dest.parent) as tmp:
    src = Path(tmp) / 'index.json'
    with open(src, 'w', encoding='utf-8') as f:
      json.dump(index, f, ensure_ascii=False, indent=2)
      f.write('\n')
    replace(src, dest)


def load_project_context(root:Path) -> list[ContextModule]:
  '''
  Load existing indexes of the project and its immediate dependencies, resolving module paths for the caller.
  Raises for invalid or unreadable indexes, or if no indexes are found.
  '''
  if not is_dir(root, follow=True): raise ValueError(f'not a project directory: {root!s}')
  roots = [root]
  deps_dir = root / 'deps'
  if is_dir(deps_dir, follow=True):
    roots.extend(deps_dir / name for name in list_dir(deps_dir) if is_dir(deps_dir / name, follow=True))
  seen:set[str] = set()
  modules:list[ContextModule] = []
  found = False
  for project in roots:
    real = real_path(project)
    if real in seen: continue
    seen.add(real)
    src = project / index_path
    try: index, _ = load_context_index(src)
    except FileNotFoundError:
      if project == root or is_file(project / ctx_name, follow=True):
        errL(f'craft-context query: {src}: no index; run craft-context index at the project root.')
      continue
    except (UnicodeError, ValueError) as e:
      raise ValueError(f'{src}: {e} Run craft-context index at the project root.') from e
    found = True
    files = index['files']
    modules.extend(ContextModule(path=str((project / rel).collapse_dotdot()),
      keywords=files[rel]['keywords'], status=files[rel]['status']) for rel in prefer_stub_paths(files))
  if not found:
    raise ValueError(f'no indexes found in {root!s} or its deps/ directories; use source search instead.')
  return modules


def load_context_index(path:Path) -> tuple[ContextIndex,int]:
  '''
  Load the index and return it along with the mtime of the index file.
  Raises for missing, unreadable, invalid or prior version indexes.
  '''
  stat = file_stat(path, follow=True)
  with open(path, encoding='utf-8') as f: data = json.load(f)
  if not isinstance(data, dict) or data.get('version') != index_version:
    raise ValueError(f'expected index version {index_version}.')
  files = data.get('files')
  if not isinstance(files, dict): raise ValueError('expected a files object.')
  for rel, record in files.items():
    if (not rel or is_path_abs(rel) or not isinstance(record, dict)
     or type(record.get('size')) is not int or type(record.get('mtime_ns')) is not int
     or not isinstance(record.get('sha256'), str)
     or not isinstance(record.get('keywords'), list) or not all(isinstance(k, str) for k in record['keywords'])
     or not isinstance(record.get('status'), str)):
      raise ValueError(f'invalid record for {rel!r}.')
  return ContextIndex(version=index_version, files=files), stat.st_mtime_ns


def context_words(text:str) -> set[str]:
  'Split case-folded text into words, treating punctuation and underscores as separators.'
  return set(re.findall(r'[^\W_]+', text.casefold()))


def module_name_words(path:str) -> set[str]:
  "Return the words of the module name of `path`; `__init__` or `__main__` module use the parent package name."
  module_path = Path(path)
  name = module_path.name.partition('.')[0]
  if name in ('__init__', '__main__'):
    parent = module_path.parent
    name = parent.name if parent.has_name else ''
  return context_words(name)


def query_context_modules(modules:list[ContextModule], words:list[str]) -> list[tuple[int,str,str,list[str]]]:
  '''
  Scan keyword records and module names.
  Return scores, paths, statuses and matching keyword phrases in descending score order.
  '''
  query_words = context_words(' '.join(words))
  if not query_words: raise ValueError('expected at least one query word.')
  results:list[tuple[int,str,str,list[str]]] = []
  preferred = set(prefer_stub_paths(module['path'] for module in modules))
  for module in modules:
    if module['path'] not in preferred: continue
    matched_words = query_words & module_name_words(module['path'])
    keywords:list[str] = []
    for keyword in module['keywords']:
      if matches := query_words & context_words(keyword):
        matched_words.update(matches)
        keywords.append(keyword)
    if matched_words: results.append((len(matched_words), module['path'], module['status'], keywords))
  results.sort(key=lambda result: (-result[0], result[1]))
  return results


context_keywords_name = '_context_keywords_'
context_status_name = '_context_status_'
context_meta_names = (context_keywords_name, context_status_name)
max_keyword_words = 3


def extract_context_meta(tree:Module) -> tuple[list[str],str]:
  '''
  Extract the optional top-level _context_keywords_ and _context_status_ literals.
  Return the keywords (empty if undeclared) and status (empty if undeclared).
  Raise ValueError for invalid or repeated declarations.
  '''
  keywords:list[str]|None = None
  status:str|None = None
  for node in tree.body:
    if isinstance(node, Assign):
      names = [target.id for target in node.targets if isinstance(target, Name) and target.id in context_meta_names]
    elif isinstance(node, AnnAssign) and node.simple and isinstance(node.target, Name):
      names = [node.target.id] if node.target.id in context_meta_names else []
    else:
      continue
    value_node = node.value
    if value_node is None: continue # An annotation alone does not assign a value.
    for name in names:
      label = f'{name} at line {node.lineno}'
      if name == context_keywords_name:
        if keywords is not None: raise ValueError(f'{label}: repeated declaration.')
        keywords = validate_context_keywords(label, value_node)
      else:
        if status is not None: raise ValueError(f'{label}: repeated declaration.')
        status = validate_context_status(label, value_node)
  return (keywords or []), (status or '')


def warn_interface_docs(trees:dict[str,Module]) -> None:
  'Warn about .py documentation or metadata hidden by a paired .pyi; all trees must already have valid metadata.'
  for path, tree in trees.items():
    if not path.endswith('.py') or (interface := trees.get(path + 'i')) is None: continue
    interface_docs = documentation_values(interface)
    for name, entries in documentation_values(tree).items():
      counterparts = interface_docs.get(name, [])
      for value, line in entries:
        if any(value == other for other, _ in counterparts): continue
        target_line = counterparts[0][1] if counterparts else 1
        errL(f'craft-context validate: {path}:{line}: warning: {name} is absent from or differs from '
          f'{path}i:{target_line}; .pyi takes precedence.')


def documentation_values(tree:Module) -> dict[str,list[tuple[object,int]]]:
  '''
  Collect cleaned docstrings by qualified name and top-level context literals, with source lines.
  Keep repeated declarations such as overloads; any identical interface docstring satisfies a .py docstring.
  '''
  values:dict[str,list[tuple[object,int]]] = {}

  def walk(node:AST, name:str) -> None:
    if isinstance(node, (Module, ClassDef, FunctionDef, AsyncFunctionDef)):
      if (doc := get_docstring(node)) is not None:
        values.setdefault(f'{name or "<module>"} docstring', []).append((doc.strip(), node.body[0].lineno))
    for child in iter_child_nodes(node):
      child_name = name
      if isinstance(child, (ClassDef, FunctionDef, AsyncFunctionDef)):
        child_name = f'{name}.{child.name}' if name else child.name
      walk(child, child_name)

  walk(tree, '')
  for node in tree.body:
    if isinstance(node, Assign):
      names = [target.id for target in node.targets if isinstance(target, Name)]
    elif isinstance(node, AnnAssign) and node.simple and isinstance(node.target, Name):
      names = [node.target.id]
    else:
      continue
    if node.value is None: continue
    for name in names:
      if name in context_meta_names: values[name] = [(literal_eval(node.value), node.lineno)]
  return values


def validate_context_keywords(label:str, value_node:expr) -> list[str]:
  'Evaluate and validate a _context_keywords_ literal.'
  try: value = literal_eval(value_node)
  except (ValueError, TypeError, SyntaxError):
    raise ValueError(f'{label}: expected a literal list of strings.') from None
  if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
    raise ValueError(f'{label}: expected a literal list of strings.')
  seen:set[str] = set()
  for keyword in value:
    if not context_words(keyword): raise ValueError(f'{label}: keyword has no matchable words: {keyword!r}.')
    if len(keyword.split()) > max_keyword_words:
      raise ValueError(f'{label}: keyword has more than {max_keyword_words} words: {keyword!r}.')
    if keyword in seen: raise ValueError(f'{label}: duplicate keyword: {keyword!r}.')
    seen.add(keyword)
  if value != (expected := sorted(value)): raise ValueError(f'{label}: keywords must be in sorted order: {expected!r}.')
  return value


def validate_context_status(label:str, value_node:expr) -> str:
  'Evaluate and validate a _context_status_ literal.'
  try: value = literal_eval(value_node)
  except (ValueError, TypeError, SyntaxError):
    raise ValueError(f'{label}: expected a literal string.') from None
  if not isinstance(value, str): raise ValueError(f'{label}: expected a literal string.')
  if not value.isprintable(): raise ValueError(f'{label}: status must be a printable single-line string: {value!r}.')
  if not context_words(value): raise ValueError(f'{label}: status has no matchable words: {value!r}.')
  return value


def find_src_paths(paths:list[Path]) -> list[Path]:
  'Expand the input paths into a list of CTX.md source paths.'
  srcs:list[Path] = []
  for path in paths:
    if is_dir(path, follow=True):
      srcs.extend(sorted(discover_src_paths(path)))
    elif not path_exists(path, follow=True):
      exit(f'craft-context error: input path does not exist: {path}')
    elif not path.has_name or path.name != ctx_name:
      exit(f'craft-context error: input file is not named {ctx_name}: {path}')
    else:
      srcs.append(path)
  return srcs


def discover_src_paths(dir_path:Path) -> Iterator[Path]:
  '''
  Discover CTX.md files recursively, skipping inaccessible entries and hidden names.
  Follow accessible directory symlinks, as for the general filesystem walker.
  Permission errors from listing the input directory propagate; only discovered entries are optional.
  Reading source files and their imports happens separately and remains strict.
  '''
  for name in list_dir(dir_path):
    path = dir_path / name
    try:
      if is_dir(path, follow=True):
        yield from discover_src_paths(path)
      elif name == ctx_name:
        yield path
    except PermissionError:
      continue


def process_path(src:Path) -> None:
  'Generate the AGENTS.md file and the CLAUDE.md symlink for the CTX.md file at `src`.'
  dir = src.parent
  blocks = [generated_warning]
  emitted = {real_path(src)}
  expand_imports(src, text=read_src(src), header='', out_dir=dir, blocks=blocks, emitted=emitted, depth=0)

  out_path = dir / agents_name
  if update_file(out_path, '\n\n'.join(blocks) + '\n'):
    outL(f'craft-context: wrote {out_path}')

  link_path = dir / claude_name
  if update_link(orig=src, link=link_path):
    outL(f'craft-context: linked {link_path} -> {src.name}')


def update_skills_links(root:Path) -> None:
  '''
  Create the skills directory and the cross-platform links to it under a command-line input root.
  An empty skills directory gets a placeholder file so that git can track it.
  Nothing is written when the layout is already in place, so a checkout that contains it works under a sandbox that denies these paths.
  '''
  skills_orig = root / skills_dir
  skills_links = [root / link_dir / 'skills' for link_dir in skills_link_dirs]
  for link in skills_links:
    validate_link(orig=skills_orig, link=link)
  try:
    make_dirs(skills_orig)
    keep_path = skills_orig / skills_keep_name
    if not list_dir(skills_orig, hidden=True):
      update_file(keep_path, '')
      outL(f'craft-context: wrote {keep_path}')
    for link_dir, link in zip(skills_link_dirs, skills_links, strict=True):
      make_dirs(root / link_dir)
      if update_link(orig=skills_orig, link=link):
        outL(f'craft-context: linked {link} -> ../{skills_dir}')
  except PermissionError as e:
    # Claude Code denies sandboxed writes to .claude/skills and to its link target; see the module documentation.
    exit(f'craft-context error: cannot set up the skills directory and links: {e}\n'
      f'  An agent sandbox may be denying the write. Run `craft-context instructions` outside of the sandbox,\n'
      f'  then commit {skills_dir} and the links to it, so that checkouts already contain them.')


def expand_imports(src:Path, text:str, *, header:str, out_dir:Path, blocks:list[str], emitted:set[str], depth:int) -> None:
  'Append a block for `src` with its imports quoted, then a block for each file that it imports, recursively, in depth-first order.'
  source = Source(name=str(src), text=text)
  imports = list(scan_imports(source))
  blocks.append(header + quote_imports(text, [token for token, _ in imports]))
  for token, import_path in imports:
    path = resolve_import(source, token, import_path)
    real = real_path(path)
    if real in emitted: continue # Claude Code dedups repeated imports; a cycle terminates here.
    emitted.add(real)
    if depth >= max_import_depth:
      source.fail((token, f'import exceeds the maximum depth of {max_import_depth}.'))
    dep_text = read_src(path)
    if dep_text.startswith(generated_warning):
      source.fail((token, f'import path is a generated file: {path}.\n'
        f'  Import the {ctx_name} source or one of the files that it imports;'
        f' the imports of a generated file are relative to the wrong directory.'))
    header = f'Contents of {rel_path(path, start=out_dir)}:\n\n'
    expand_imports(path, text=dep_text, header=header, out_dir=out_dir, blocks=blocks, emitted=emitted, depth=depth+1)


def quote_imports(text:str, tokens:list[Token]) -> str:
  'Enclose each import token of `text` in a code span, so that no reader of the generated file treats it as an import.'
  parts:list[str] = []
  pos = 0
  for token in tokens:
    parts.append(f'{text[pos:token.pos]}`{text[token.pos:token.end]}`')
    pos = token.end
  parts.append(text[pos:])
  return ''.join(parts)


def resolve_import(source:Source[str], token:Token, import_path:str) -> Path:
  'Resolve an import path against the directory of the importing file.'
  path = Path(expand_home_dir(import_path))
  if not path.is_abs: path = Path(source.name).parent / path
  path = path.collapse_dotdot()
  if not is_file(path, follow=True):
    source.fail((token, f'import path does not exist: {path}'))
  return path


# Instruction markdown lexing.

# A code fence line: a run of three or more backticks or tildes, possibly indented, possibly followed by an info string.
fence_line_re = re.compile(r'(?m)^[ \t]*(?P<fence>`{3,}|~{3,})(?P<info>[^\n]*)$')

# Characters that we accept in an import path. Anything else is ambiguous.
import_path_re = re.compile(r'[\w./~+-]+')

md_lexer = Lexer(patterns=dict(
  newline   = r'\n',
  # A code span is a run of backticks, matching content, and a closing run of exactly the same length.
  code_span = r'(?P<ticks>`+)(?:[^`\n]+|(?!(?P=ticks)(?!`))`+|\n(?![ \t]*\n))+?(?P=ticks)(?!`)',
  backtick  = r'`+', # Only matches backticks that did not form a code span.
  indent    = r'(?m:^(?:\ {4,}|\t+)(?=\S))', # A line indented far enough that markdown might read it as a code block.
  at        = r'@[^\s`]*',
  text      = r'[^@`\n]+',
))

dropped_kinds = frozenset({'newline', 'code_span', 'text'})


def scan_imports(source:Source[str]) -> Iterator[tuple[Token,str]]:
  'Yield the `@` import tokens of `source`, paired with their path text, ignoring code fences and code spans.'
  for pos, end in scan_prose_spans(source):
    for token in md_lexer.lex(source, slice(pos, end), drop=dropped_kinds):
      if token.kind == 'backtick':
        source.fail((token, 'unmatched backtick; a code span must be closed by an equal length run of backticks.'))
      if token.kind == 'indent':
        if starts_indented_code(source, token.pos):
          source.fail((token, 'indented code block; use a fenced code block instead.'))
        continue # Otherwise this is a continuation line of a list item or paragraph.
      assert token.kind == 'at', token
      yield (token, validate_import(source, token))


def starts_indented_code(source:Source[str], pos:int) -> bool:
  'Test whether an indent at `pos` would begin a markdown indented code block, which requires a preceding blank line.'
  if pos == 0: return True
  prev_line = source.text[source.get_line_start(pos-1):pos-1]
  return not prev_line.strip()


def scan_prose_spans(source:Source[str]) -> list[tuple[int,int]]:
  'Return the spans of `source` that lie outside of fenced code blocks.'
  text = source.text
  spans:list[tuple[int,int]] = []
  pos = 0
  opening:re.Match|None = None
  for m in fence_line_re.finditer(text):
    if opening is None:
      spans.append((pos, m.start()))
      opening = m
    elif closes_fence(opening, m):
      pos = m.end()
      opening = None
    #^ Otherwise the line is content of the open block; a mismatched fence cannot close it.
  if opening is not None:
    source.fail((Token(pos=opening.start(), end=opening.end()), 'unterminated code fence.'))
  spans.append((pos, len(text)))
  return spans


def closes_fence(opening:re.Match, m:re.Match) -> bool:
  'Test whether the fence line `m` closes the block opened by `opening`.'
  fence = m['fence']
  opening_fence = opening['fence']
  return fence[0] == opening_fence[0] and len(fence) >= len(opening_fence) and not m['info'].strip()


def validate_import(source:Source[str], token:Token) -> str:
  'Validate an `@` token and return the import path text. Any ambiguity is a hard error.'
  text = source.text
  path = text[token.pos+1:token.end]

  if token.pos > 0 and not text[token.pos-1].isspace():
    source.fail((token, 'ambiguous `@`; an import must be preceded by whitespace. Enclose other uses in backticks.'))

  if not path:
    source.fail((token, 'lone `@`. Enclose non-import uses in backticks.'))
  if not import_path_re.fullmatch(path):
    source.fail((token, f'ambiguous import path: {path!r}. Enclose non-import uses in backticks.'))
  if path.endswith('.'):
    source.fail((token, f'ambiguous import path: {path!r}; a trailing dot may be sentence punctuation.'))
  return path


# File output.

def read_src(path:Path) -> str:
  'Read a source file, trimmed of surrounding whitespace.'
  with open(path) as f:
    return f.read().strip()


def update_file(path:Path, text:str) -> bool:
  'Write `text` to `path` if it differs from the current contents. Return True if the file was written.'
  try:
    with open(path) as f:
      if f.read() == text: return False
  except FileNotFoundError: pass
  with open(path, 'w') as f:
    f.write(text)
  return True


def validate_link(orig:Path, link:Path) -> None:
  'Exit with an error if `link` exists but does not point to `orig`.'
  if path_exists(link, follow=False) and (not is_link(link) or real_path(link) != real_path(orig)):
    exit(f'craft-context error: cannot create symlink to {orig}; path already exists: {link}')


def update_link(orig:Path, link:Path) -> bool:
  'Create a symlink at `link` pointing to `orig` if it is not already present. Return True if the link was created.'
  validate_link(orig=orig, link=link)
  if path_exists(link, follow=False): return False
  make_link(orig, link=link)
  return True


if __name__ == '__main__': main()
