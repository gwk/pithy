# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from ast import parse as parse_ast
from hashlib import sha256
from json import dumps, loads
from os import remove, replace, symlink, utime
from tempfile import TemporaryDirectory
from time import time_ns
from unittest.mock import patch

from crafts.bin.craft_context import (ContextModule, CraftContext, extract_context_meta, FileRecord, find_src_paths,
  generated_warning, Index, load_context_index, load_project_context, process_path, Query, query_context_modules,
  refresh_context_index, update_skills_links, Validate)
from pithy.filestatus import file_stat, is_dir, is_link, path_exists
from pithy.fs import list_dir, make_dir, make_dirs, remove_empty_dir
from pithy.io import read_bytes_from_path, read_from_path, write_to_path
from pithy.path import Path
from utest import utest, utest_exc, utest_val


# Nested assignments must not override module metadata, and a standalone annotation is not a value assignment.
utest((['file locking', 'flock'], 'experimental'), extract_context_meta, parse_ast('''
_context_keywords_:list[str]
_context_keywords_:list[str] = ['file locking', 'flock']
_context_status_:str
_context_status_:str = 'experimental'
class Example:
  _context_keywords_ = ['class']
  _context_status_ = 'class'
def example():
  _context_keywords_ = ['function']
if True:
  _context_keywords_ = ['conditional']
'''))
utest(([], ''), extract_context_meta, parse_ast('"No metadata."'))
utest(([], 'obsolete; use pithy.fs'), extract_context_meta, parse_ast('_context_status_ = "obsolete; use pithy.fs"'))

# An empty declaration still counts when rejecting reassignment.
utest_exc(ValueError, extract_context_meta, parse_ast('_context_keywords_ = []\n_context_keywords_ = ["second"]'))
utest_exc(ValueError('_context_status_ at line 2: repeated declaration.'), extract_context_meta,
  parse_ast('_context_status_ = "a"\n_context_status_ = "b"'))

# Reject computed expressions without evaluating them, and reject literals with the wrong shape.
for expression in ('print("Must not execute")', '["a"] + ["b"]', '("a", "b")', '["a", 1]'):
  utest_exc(ValueError, extract_context_meta, parse_ast(f'_context_keywords_ = {expression}'))
for expression in ('print("Must not execute")', '"a" + "b"', '["a"]', '1'):
  utest_exc(ValueError('_context_status_ at line 1: expected a literal string.'), extract_context_meta,
    parse_ast(f'_context_status_ = {expression}'))
for status in ('""', '"-"', '"a\\nb"', '"a\\tb"'):
  utest_exc(ValueError, extract_context_meta, parse_ast(f'_context_status_ = {status}'))

utest_exc(ValueError("_context_keywords_ at line 1: duplicate keyword: 'flock'."), extract_context_meta,
  parse_ast('_context_keywords_ = ["flock", "file locking", "flock"]'))
utest_exc(ValueError("_context_keywords_ at line 1: keywords must be in sorted order: ['file locking', 'flock']."),
  extract_context_meta, parse_ast('_context_keywords_ = ["flock", "file locking"]'))
utest_exc(ValueError("_context_keywords_ at line 1: keywords must be in sorted order: ['HTTP', 'api']."), extract_context_meta,
  parse_ast('_context_keywords_ = ["api", "HTTP"]'))
for blank in ('""', '" "', '"---"', '"_"'):
  utest_exc(ValueError(f'_context_keywords_ at line 1: keyword has no matchable words: {blank[1:-1]!r}.'),
    extract_context_meta, parse_ast(f'_context_keywords_ = [{blank}]'))
utest((['A', 'a'], ''), extract_context_meta, parse_ast('_context_keywords_ = ["A", "a"]'))
utest((['fcntl.flock', 'three word phrase'], ''), extract_context_meta,
  parse_ast('_context_keywords_ = ["fcntl.flock", "three word phrase"]'))
utest_exc(ValueError("_context_keywords_ at line 1: keyword has more than 3 words: 'a four word phrase'."),
  extract_context_meta, parse_ast('_context_keywords_ = ["a four word phrase"]'))
utest(CraftContext(cmd=Validate(paths=[Path('pkg')], root=Path('library'))), CraftContext.parse,
  ['validate', '-root', 'library', 'pkg'])


modules = [
  ContextModule(path='locking.py', keywords=['locking'], status=''),
  ContextModule(path='advisory_lock.py', keywords=['file locking', 'flock', 'advisory lock'], status=''),
  ContextModule(path='files.py', keywords=['file', 'file format'], status='obsolete'),
]
expected_matches = [
  (2, 'advisory_lock.py', '', ['file locking']),
  (1, 'files.py', 'obsolete', ['file', 'file format']),
  (1, 'locking.py', '', ['locking']),
]
utest(expected_matches, query_context_modules, modules, ['FILE locking'])
utest(expected_matches, query_context_modules, modules, ['file', 'locking', 'file'])
utest(expected_matches, query_context_modules, modules, ['file_locking'])
utest([(1, 'advisory_lock.py', '', ['flock'])], query_context_modules, modules, ['flock', 'unknown'])
utest([(1, 'advisory_lock.py', '', ['advisory lock'])], query_context_modules, modules, ['lock'])
utest([(1, 'files.py', 'obsolete', [])], query_context_modules, modules, ['files'])
utest([], query_context_modules, modules, ['floc'])

# Module name words match as keywords; package modules take the package name, and compound suffixes are dropped.
name_modules = [
  ContextModule(path='pkg/web_server/__init__.py', keywords=['http'], status=''),
  ContextModule(path='pkg/tool/__main__.py', keywords=['cli'], status=''),
  ContextModule(path='pkg/pool.ut.py', keywords=['tests'], status=''),
]
utest([(2, 'pkg/web_server/__init__.py', '', ['http'])], query_context_modules, name_modules, ['server', 'http', 'init'])
utest([(1, 'pkg/tool/__main__.py', '', [])], query_context_modules, name_modules, ['tool', 'main'])
utest([(1, 'pkg/pool.ut.py', '', [])], query_context_modules, name_modules, ['pool', 'ut'])
utest_exc(ValueError, query_context_modules, modules, ['---'])
utest_exc(ValueError, query_context_modules, modules, [])
utest(CraftContext(cmd=Query(words=['file locking'], root=Path('library'))), CraftContext.parse,
  ['query', '-root', 'library', 'file locking'])


with TemporaryDirectory() as tmp:
  workspace = Path(tmp)
  project = workspace / 'project'
  dependency = workspace / 'library'
  make_dirs(project / 'deps')
  make_dir(project / 'context')
  write_to_path(project / 'file.py', '_context_keywords_ = ["file"]\n_context_status_ = "unmaintained"\n')
  make_dirs(dependency / 'context')
  write_to_path(dependency / 'lock.py', '_context_keywords_ = ["fcntl.flock", "file locking"]\n')
  symlink(dependency, project / 'deps/library')
  symlink(dependency, project / 'deps/library-alias')
  symlink(project, project / 'deps/self')
  make_dir(project / 'deps/unindexed')
  dep_index = dependency / 'context/index.json'
  expected_local = ContextModule(path=f'{project}/file.py', keywords=['file'], status='unmaintained')
  expected_dep = ContextModule(path=f'{project}/deps/library/lock.py', keywords=['fcntl.flock', 'file locking'], status='')

  # Indexing the project does not create or refresh dependency indexes.
  with patch('crafts.bin.craft_context.outL'):
    Index(root=project).run()
  utest(False, path_exists, dep_index, follow=True)
  with patch('crafts.bin.craft_context.errL') as errors:
    utest([expected_local], load_project_context, project)
    utest_val(0, errors.call_count)
  utest(False, path_exists, dep_index, follow=True)
  write_to_path(project / 'deps/unindexed/CTX.md', '')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=dependency).run()

  # Queries use stored keywords even after sources change, without scanning or acquiring a writer lock.
  write_to_path(dependency / 'lock.py', 'def broken(\n')
  remove(project / 'file.py')
  remove(project / 'context/index.lock')
  remove(dependency / 'context/index.lock')
  project_index = project / 'context/index.json'
  snapshots = [(path, read_bytes_from_path(path), file_stat(path, follow=True).st_mtime_ns) for path in (project_index, dep_index)]
  with patch('crafts.bin.craft_context.scan_context_files', side_effect=AssertionError('Query scanned sources')), \
   patch('crafts.bin.craft_context.advisory_lock', side_effect=AssertionError('Query acquired a lock')), \
   patch('crafts.bin.craft_context.errL') as errors, patch('crafts.bin.craft_context.outL') as output:
    utest([expected_local, expected_dep], load_project_context, project)
    Query(root=project, words=['file locking']).run()
    utest([((f'{project}/deps/library/lock.py: file locking',), {}), ((f'{project}/file.py (unmaintained): file',), {})],
      lambda: output.call_args_list)
    utest_val(2, errors.call_count)
  for path, data, mtime_ns in snapshots:
    utest(data, read_bytes_from_path, path)
    utest(mtime_ns, lambda: file_stat(path, follow=True).st_mtime_ns)
    utest(['index.json'], list_dir, str(path.parent))
  utest(False, path_exists, project / 'deps/unindexed/context', follow=True)

  # Do not recurse into dependencies' own dependency trees.
  make_dirs(dependency / 'deps/transitive/context')
  write_to_path(dependency / 'deps/transitive/context/index.json', 'invalid JSON')
  with patch('crafts.bin.craft_context.errL'):
    utest([expected_local, expected_dep], load_project_context, project)

  # Invalid or outdated indexes fail without being rewritten.
  for invalid in ('invalid JSON', dumps({'version': 0, 'modules': []})):
    write_to_path(dep_index, invalid)
    utest_exc(ValueError, load_project_context, project)
    utest(invalid, read_from_path, dep_index)
  with patch('crafts.bin.craft_context.load_context_index', side_effect=PermissionError('Cannot read')):
    utest_exc(PermissionError, load_project_context, project)
  remove(project / 'deps/unindexed/CTX.md')
  with patch('crafts.bin.craft_context.errL') as errors:
    utest_exc(ValueError, load_project_context, project / 'deps/unindexed')
    utest_val(1, errors.call_count)
  utest_exc(ValueError, load_project_context, workspace / 'missing')


with TemporaryDirectory() as tmp:
  root = Path(tmp)
  dependency = root / 'deps/library'
  make_dirs(root / 'web_server')
  make_dirs(dependency / 'server_tool')
  write_to_path(root / 'web_server/__init__.py', 'raise RuntimeError("Do not import")\n')
  write_to_path(root / 'server_pool.py', '_context_keywords_ = []\n')
  write_to_path(root / 'unrelated.py', '')
  write_to_path(dependency / 'server_tool/__main__.py', '')
  write_to_path(dependency / 'server.py', '_context_keywords_ = ["http"]\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
    Index(root=dependency).run()

  # Name matching includes modules without metadata in both the project and its dependencies.
  # Package names and empty keyword lists work, and name and keyword matches share the same ranking.
  with patch('crafts.bin.craft_context.outL') as output:
    Query(root=root, words=['SERVER', 'http']).run()
    utest([
      ((f'{dependency}/server.py: http',), {}),
      ((f'{dependency}/server_tool/__main__.py',), {}),
      ((f'{root}/server_pool.py',), {}),
      ((f'{root}/web_server/__init__.py',), {}),
    ], lambda: output.call_args_list)


with TemporaryDirectory() as tmp:
  root = Path(tmp)
  skills = root / 'context/skills'
  links = [root / '.claude/skills', root / '.agents/skills']

  # The first run creates the directory, its placeholder and both links.
  with patch('crafts.bin.craft_context.outL') as output:
    update_skills_links(root)
    utest(3, lambda: output.call_count)
  utest(['.gitkeep'], list_dir, str(skills), hidden=True)
  for link in links:
    utest(True, is_link, link)
    utest(True, is_dir, link, follow=True)

  # A complete layout is left untouched, which is what lets a checkout that contains it pass under a sandbox.
  with patch('crafts.bin.craft_context.outL') as output, \
   patch('crafts.bin.craft_context.update_file', side_effect=AssertionError('Wrote the placeholder')), \
   patch('crafts.bin.craft_context.make_link', side_effect=AssertionError('Created a link')):
    update_skills_links(root)
    utest(0, lambda: output.call_count)

  # A directory that holds skills does not need the placeholder.
  remove(skills / '.gitkeep')
  make_dir(skills / 'example')
  with patch('crafts.bin.craft_context.outL'):
    update_skills_links(root)
  utest(['example'], list_dir, str(skills), hidden=True)

  # A denied write exits with an explanation instead of a traceback.
  remove(links[0])
  with patch('crafts.bin.craft_context.make_link', side_effect=PermissionError('denied')):
    utest_exc(SystemExit, update_skills_links, root)


old_time_ns = 1_000_000_000_000_000_000 # An mtime well before any index build.

def write_source(path:Path, text:str, mtime_ns:int=old_time_ns) -> None:
  'Write a source file with a fixed mtime so that stat comparisons are deterministic.'
  write_to_path(path, text)
  utime(path, ns=(mtime_ns, mtime_ns))


with TemporaryDirectory() as tmp:
  root = Path(tmp)
  lock_source = ('"""Do not index this docstring."""\n_context_keywords_ = ["file locking", "flock"]\n'
    'raise RuntimeError("Do not import")\n')
  write_source(root / 'lock.py', lock_source)
  write_source(root / 'undocumented.py', '"Only a docstring."\n')
  write_source(root / 'empty.py', '_context_keywords_ = []\n')
  # A real dependency checkout is indexed at its own root, not by the dependent project.
  make_dirs(root / 'deps/library')
  write_source(root / 'deps/library/lock.py', '_context_keywords_ = ["dependency"]\n')
  index = root / 'context/index.json'
  Validate(root=root).run()
  utest(False, path_exists, index.parent, follow=True)
  with patch('crafts.bin.craft_context.outL') as output:
    Index(root=root).run()
    utest([((f'craft-context: wrote {tmp}/context/index.json',), {})], lambda: output.call_args_list)
  lock_record = FileRecord(size=len(lock_source), mtime_ns=old_time_ns, sha256=sha256(lock_source.encode()).hexdigest(),
    keywords=['file locking', 'flock'], status='')
  utest({'version': 2, 'files': {
    'empty.py': FileRecord(size=24, mtime_ns=old_time_ns, sha256=sha256(b'_context_keywords_ = []\n').hexdigest(), keywords=[],
      status=''),
    'lock.py': lock_record,
    'undocumented.py': FileRecord(size=20, mtime_ns=old_time_ns, sha256=sha256(b'"Only a docstring."\n').hexdigest(),
      keywords=[], status='')}}, loads, read_from_path(index))
  utest((loads(read_from_path(index)), file_stat(index, follow=True).st_mtime_ns), load_context_index, index)
  first_build = read_bytes_from_path(index)
  index_mtime_ns = file_stat(index, follow=True).st_mtime_ns
  Validate(root=root).run()
  utest(index_mtime_ns, lambda: file_stat(index, follow=True).st_mtime_ns)

  # Unchanged files are skipped by stat without hashing or writing; overlapping paths are visited once.
  with patch('crafts.bin.craft_context.outL') as output, patch('crafts.bin.craft_context.sha256') as digest:
    Index(root=root, paths=[root / 'lock.py', Path('lock.py')]).run()
    utest([((f'craft-context: up to date: {tmp}/context/index.json',), {})], lambda: output.call_args_list)
    utest(0, lambda: digest.call_count)
  utest(index_mtime_ns, lambda: file_stat(index, follow=True).st_mtime_ns)

  # A bumped mtime with identical content is confirmed by digest without parsing, and the stat is recorded.
  utime(root / 'lock.py', ns=(old_time_ns + 1, old_time_ns + 1))
  with patch('crafts.bin.craft_context.outL'), patch('crafts.bin.craft_context.parse_ast') as parse:
    Index(root=root).run()
    utest(0, lambda: parse.call_count)
  utest({**lock_record, 'mtime_ns': old_time_ns + 1}, lambda: loads(read_from_path(index))['files']['lock.py'])

  # Changed content is reparsed.
  write_source(root / 'lock.py', '_context_keywords_ = ["changed"]\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  utest(['changed'], lambda: loads(read_from_path(index))['files']['lock.py']['keywords'])

  # A file whose mtime is not older than the index is digested on every run, guarding against racy writes.
  future_ns = time_ns() + 10**12
  utime(root / 'lock.py', ns=(future_ns, future_ns))
  for _ in range(2):
    with patch('crafts.bin.craft_context.outL'), patch('crafts.bin.craft_context.sha256', wraps=sha256) as digest:
      Index(root=root).run()
      utest(1, lambda: digest.call_count)
  write_source(root / 'lock.py', lock_source)
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  utest(first_build, read_bytes_from_path, index)

  # Reject malformed sources and metadata without publishing a partial index.
  bad_source = root / 'bad.py'
  for source in ('_context_keywords_ = [42]', '_context_keywords_ = ["flock", "flock"]', '_context_keywords_ = [" "]',
   '_context_keywords_ = ["flock", "file locking"]', '_context_status_ = ""', 'def broken('):
    write_source(bad_source, source)
    with patch('crafts.bin.craft_context.errL'), patch('crafts.bin.craft_context.outL') as output:
      utest_exc(SystemExit('craft-context index: 1 source errors; index not written.'), Index(root=root).run)
      utest_exc(SystemExit('craft-context validate: 1 source errors.'), Validate(root=root).run)
      utest([], lambda: output.call_args_list)
    utest(first_build, read_bytes_from_path, index)
  remove(bad_source)

  # Scanning a subset refreshes only records under the given paths; a full scan drops the rest.
  make_dir(root / 'sub')
  write_source(root / 'sub/a.py', '_context_keywords_ = ["a"]\n')
  write_source(root / 'sub/b.py', '_context_keywords_ = ["b"]\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  remove(root / 'sub/b.py')
  remove(root / 'undocumented.py')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root, paths=[Path('sub')]).run()
  utest(['empty.py', 'lock.py', 'sub/a.py', 'undocumented.py'], lambda: list(loads(read_from_path(index))['files']))
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  utest(['empty.py', 'lock.py', 'sub/a.py'], lambda: list(loads(read_from_path(index))['files']))
  remove(root / 'sub/a.py')
  remove_empty_dir(root / 'sub')
  write_source(root / 'undocumented.py', '"Only a docstring."\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  utest(first_build, read_bytes_from_path, index)

  # Relative paths still locate the source after moving the project; querying leaves cached records intact.
  moved_root = root / 'moved'
  make_dir(moved_root)
  replace(root / 'context', moved_root / 'context')
  replace(root / 'lock.py', moved_root / 'lock.py')
  index = moved_root / 'context/index.json'
  with patch('crafts.bin.craft_context.outL') as output, patch('crafts.bin.craft_context.parse_ast') as parse:
    Query(root=moved_root, words=['locking']).run()
    utest([((f'{moved_root}/lock.py: file locking',), {})], lambda: output.call_args_list)
    utest(0, lambda: parse.call_count)
  utest(['empty.py', 'lock.py', 'undocumented.py'], lambda: list(loads(read_from_path(index))['files']))
  moved_build = read_bytes_from_path(index)

  # A failed replacement leaves the old index intact and cleans up the temporary directory.
  write_source(moved_root / 'lock.py', '"No keywords."\n')
  with patch('crafts.bin.craft_context.replace', side_effect=OSError('Cannot replace')):
    utest_exc(OSError, Index(root=moved_root).run)
  utest(moved_build, read_bytes_from_path, index)
  utest(['index.json', 'index.lock'], list_dir, str(index.parent))

  # Rebuilding drops keywords whose source no longer advertises them, but retains the module for name matching.
  plain_lock = ContextModule(path='lock.py', keywords=[], status='')
  with patch('crafts.bin.craft_context.outL'):
    utest(([plain_lock], True), refresh_context_index, moved_root, [Path('.')], command='index')

  # A status alone is enough for a module to be returned.
  write_source(moved_root / 'lock.py', '_context_status_ = "obsolete"\n')
  with patch('crafts.bin.craft_context.outL'):
    utest(([ContextModule(path='lock.py', keywords=[], status='obsolete')], True), refresh_context_index, moved_root, [Path('.')],
      command='index')
  write_source(moved_root / 'lock.py', '"No keywords."\n')

  # Loading raises without logging or modifying the index; refresh handles invalid indexes by rebuilding.
  utest_exc(FileNotFoundError, load_context_index, moved_root / 'missing.json')
  for invalid in (dumps({'version': 0, 'modules': []}), 'invalid JSON',
   dumps({'version': 1, 'files': {'bad.py': {'size': 1, 'mtime_ns': 1, 'sha256': '', 'keywords': []}}}),
   dumps({'version': 2, 'files': []}), dumps({'version': 2, 'files': {'': {}}}),
   dumps({'version': 2, 'files': {'/absolute.py': {'size': 1, 'mtime_ns': 1, 'sha256': '', 'keywords': [], 'status': ''}}}),
   dumps({'version': 2, 'files': {'bad.py': {'size': 1.0, 'mtime_ns': 1, 'sha256': '', 'keywords': [], 'status': ''}}}),
   dumps({'version': 2, 'files': {'bad.py': {'size': 1, 'mtime_ns': 1, 'sha256': '', 'keywords': [1], 'status': ''}}}),
   dumps({'version': 2, 'files': {'bad.py': {'size': 1, 'mtime_ns': 1, 'sha256': '', 'keywords': []}}})):
    write_to_path(index, invalid)
    with patch('crafts.bin.craft_context.errL') as errors:
      utest_exc(ValueError, load_context_index, index)
      utest(0, lambda: errors.call_count)
      utest(invalid, read_from_path, index)
      utest(([plain_lock], True), refresh_context_index, moved_root, [Path('.')], command='index')
      utest(1, lambda: errors.call_count)
    utest(['lock.py'], lambda: list(load_context_index(index)[0]['files']))
  with patch('crafts.bin.craft_context.load_context_index', side_effect=PermissionError('Cannot read')):
    utest_exc(PermissionError, refresh_context_index, moved_root, [Path('.')], command='index')


with TemporaryDirectory() as tmp:
  root = Path(tmp)
  src = root / 'CTX.md'
  write_to_path(src, 'Root context.\n')
  nested = root / 'nested'
  make_dir(nested)
  nested_src = nested / 'CTX.md'
  write_to_path(nested_src, 'Nested context.\n')
  private = root / 'private'
  make_dir(private)
  write_to_path(private / 'CTX.md', 'Private context.\n')
  link = root / '_plan.md'
  symlink(private / 'plan.md', link)
  hidden = root / '.hidden'
  make_dir(hidden)
  write_to_path(hidden / 'CTX.md', 'Hidden context.\n')

  # Model both sandbox EPERM while following a symlink and EACCES while listing a directory.
  # Mock the failures so the tests also exercise them when run by a privileged user.
  def checked_is_dir(path:Path, *, follow:bool) -> bool|None:
    if path == link: raise PermissionError(1, 'Operation not permitted', str(path))
    return is_dir(path, follow=follow)

  def checked_list_dir(path:Path) -> list[str]:
    if path == private: raise PermissionError(13, 'Permission denied', str(path))
    return list_dir(path)

  with patch('crafts.bin.craft_context.is_dir', side_effect=checked_is_dir), \
    patch('crafts.bin.craft_context.list_dir', side_effect=checked_list_dir):
    utest(sorted([src, nested_src]), find_src_paths, [root])
    utest_exc(PermissionError, find_src_paths, [link])
    utest_exc(PermissionError, find_src_paths, [private])
    utest([src], find_src_paths, [src])

  # Accessible directory symlinks retain nested context discovery.
  alias = root / 'alias'
  symlink(nested, alias)
  utest([alias / 'CTX.md'], find_src_paths, [alias])

  # Source and import reads must fail rather than silently producing incomplete instructions.
  with patch('builtins.open', side_effect=PermissionError(13, 'Permission denied')):
    utest_exc(PermissionError, process_path, src)
  write_to_path(src, '@nested/CTX.md\n')
  with patch('crafts.bin.craft_context.read_src', side_effect=['@nested/CTX.md', PermissionError(13, 'Permission denied')]):
    utest_exc(PermissionError, process_path, src)


# Import tokens are quoted in the generated file so that Claude Code does not import the files a second time.
# A repeated import is quoted but emitted once; an existing code span is left alone.
with TemporaryDirectory() as tmp:
  root = Path(tmp)
  src = root / 'CTX.md'
  write_to_path(src, 'Root.\n@sub/a.md and `@literal`.\n* @sub/b.md\n')
  sub_dir = root / 'sub'
  make_dir(sub_dir)
  write_to_path(sub_dir / 'a.md', 'A.\n@./b.md\n')
  write_to_path(sub_dir / 'b.md', 'B.\n')
  with patch('crafts.bin.craft_context.outL'): process_path(src)
  utest('\n\n'.join([
    generated_warning,
    'Root.\n`@sub/a.md` and `@literal`.\n* `@sub/b.md`',
    'Contents of sub/a.md:\n\nA.\n`@./b.md`',
    'Contents of sub/b.md:\n\nB.']) + '\n',
    read_from_path, root / 'AGENTS.md')
  utest(True, is_link, root / 'CLAUDE.md')


# A chain of four import hops is the deepest that Claude Code loads; a fifth hop is an error rather than a silent omission.
with TemporaryDirectory() as tmp:
  root = Path(tmp)
  src = root / 'CTX.md'
  write_to_path(src, '@1.md\n')
  for i in range(1, 4): write_to_path(root / f'{i}.md', f'@{i+1}.md\n')
  write_to_path(root / '4.md', 'Four.\n')
  with patch('crafts.bin.craft_context.outL'): process_path(src)
  utest(True, read_from_path(root / 'AGENTS.md').endswith, 'Contents of 4.md:\n\nFour.\n',
    _utest_label='four hops are expanded')
  write_to_path(root / '4.md', '@5.md\n')
  write_to_path(root / '5.md', 'Five.\n')

  def depth_error() -> bool:
    try: process_path(src)
    except SystemExit as e: return 'import exceeds the maximum depth of 4.' in str(e)
    return False

  utest(True, depth_error)


# Both files are validated and cached, while queries use only the interface's metadata and source path.
with TemporaryDirectory() as tmp:
  root = Path(tmp)
  impl_path = root / 'native.py'
  interface = root / 'native.pyi'
  write_source(impl_path, '_context_keywords_ = ["implementation"]\n')
  write_source(interface, '_context_keywords_:list[str] = ["interface"]\n_context_status_:str = "experimental"\n'
    'raise RuntimeError("Never execute interfaces")\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  index = root / 'context/index.json'
  utest(['native.py', 'native.pyi'], lambda: list(loads(read_from_path(index))['files']))
  utest([(1, f'{root}/native.pyi', 'experimental', ['interface'])],
    query_context_modules, load_project_context(root), ['interface', 'implementation'])
  utest([], query_context_modules, load_project_context(root), ['implementation'])
  # A no-op scan does not reparse or rewrite either file.
  mtime = file_stat(index, follow=True).st_mtime_ns
  with patch('crafts.bin.craft_context.outL'), patch('crafts.bin.craft_context.parse_ast') as parse:
    Index(root=root).run()
    utest(0, lambda: parse.call_count)
  utest(mtime, lambda: file_stat(index, follow=True).st_mtime_ns)
  # Updating an explicit interface leaves its companion's cached record intact.
  write_source(interface, '_context_keywords_ = ["updated"]\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root, paths=[Path('native.pyi')]).run()
  utest(['implementation'], lambda: loads(read_from_path(index))['files']['native.py']['keywords'])
  utest([(1, f'{root}/native.pyi', '', ['updated'])], query_context_modules, load_project_context(root), ['updated'])
  # An invalid interface fails validation and cannot replace a good index.
  before = read_bytes_from_path(index)
  for content in ('def broken(', '_context_keywords_ = [42]'):
    write_source(interface, content)
    with patch('crafts.bin.craft_context.errL'), patch('crafts.bin.craft_context.outL'):
      utest_exc(SystemExit, Validate(root=root, paths=[Path('native.py')]).run)
      utest_exc(SystemExit, Index(root=root).run)
    utest(before, read_bytes_from_path, index)
  # Removing an interface restores the implementation to queries after refreshing its directory.
  remove(interface)
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  utest([(1, f'{root}/native.py', '', ['implementation'])],
    query_context_modules, load_project_context(root), ['implementation'])
  # Adding and renaming an interface is discovered even when no existing file changed.
  write_source(interface, '_context_keywords_ = ["interface"]\n')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  replace(interface, root / 'renamed.pyi')
  with patch('crafts.bin.craft_context.outL'):
    Index(root=root).run()
  utest([f'{root}/native.py', f'{root}/renamed.pyi'], lambda: [m['path'] for m in load_project_context(root)])


# Warnings include both source paths. Equal docs, including indentation differences, are allowed.
with TemporaryDirectory() as tmp:
  root = Path(tmp)
  impl_path = root / 'paired.py'
  interface = root / 'paired.pyi'
  write_source(impl_path, '''\
"Module docs."
_context_keywords_ = ['native']
_context_status_ = 'experimental'
class C:
  "Class docs."
  def f(self):
    """Method docs.

    Details.
    """
async def g():
  "Async docs."
''')
  write_source(interface, '''\
"Module docs."
_context_keywords_:list[str] = ['native']
_context_status_:str = 'experimental'
class C:
    "Class docs."
    def f(self):
        """Method docs.

        Details.
        """
async def g():
    "Async docs."
def extra():
    "Interface-only docs."
''')
  with patch('crafts.bin.craft_context.errL') as errors:
    Validate(root=root).run()
    utest([], lambda: errors.call_args_list)
  write_source(interface, '''\
"Changed module docs."
_context_keywords_ = []
class C:
  def f(self): ...
async def g():
  "Changed async docs."
''')
  for target in ('paired.py', 'paired.pyi', '.'):
    with patch('crafts.bin.craft_context.errL') as errors:
      Validate(root=root, paths=[Path(target)]).run()
      messages = [args[0][0] for args in errors.call_args_list]
    utest(6, len, messages) # Module, class, method, async function, keywords and status.
    utest(True, lambda: all(f'{impl_path}:' in m and f'{interface}:' in m and 'warning:' in m for m in messages))
    utest(True, lambda: any('C.f docstring' in m for m in messages))
  utest(False, path_exists, root / 'context', follow=True)
