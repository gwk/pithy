# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

import ast
import builtins
from collections import Counter, defaultdict, deque, namedtuple, OrderedDict
from collections.abc import Callable
from copy import copy
from dataclasses import dataclass
from datetime import date, datetime, time
from enum import IntEnum, StrEnum
from pickle import dumps as pickle_dumps, loads as pickle_loads
from traceback import format_exception
from typing import Annotated, Any, ClassVar, Literal, NamedTuple, TypeForm, TypeVar

import pithy.transtruct
from pithy.secrets import SecretStr
from pithy.transtruct import (bool_for_val, EntryKey, EntryVal, Transtructor, TranstructorInputError, TranstructorSchemaError,
  TranstructorSelectorError, UnpicklableType)
from utest import utest, utest_exc, utest_val


ttor = Transtructor(strict=False, sensitive=True)

# Primitive types.

utest(0, ttor.transtruct, int, 0)
utest(0, ttor.transtruct, int, 0.0)
utest_exc(TranstructorInputError, ttor.transtruct, int, 0.9) # Fractional floats are rejected.
utest(0, ttor.transtruct, int, '0')

utest(0.0, ttor.transtruct, float, 0.0)
utest(0.0, ttor.transtruct, float, 0)
utest(0.0, ttor.transtruct, float, '0.0')

utest('0', ttor.transtruct, str, '0')
utest_exc(TranstructorInputError, ttor.transtruct, str, 0)
utest_exc(TranstructorInputError, ttor.transtruct, str, 0.0)

utest(1, ttor.transtruct, object, 1) # object passes any value through.

# Bool conversion accepts only well-known values; unknown values are rejected.
utest(True, ttor.transtruct, bool, True)
utest(False, ttor.transtruct, bool, False)
utest(True, ttor.transtruct, bool, 'true')
utest(False, ttor.transtruct, bool, 'false')
utest(True, ttor.transtruct, bool, '1')
utest(False, ttor.transtruct, bool, '0')
utest(True, ttor.transtruct, bool, 'yes')
utest(False, ttor.transtruct, bool, 'no')
utest(False, ttor.transtruct, bool, '') # Empty string maps to False.
utest(False, ttor.transtruct, bool, 0)
utest(True, ttor.transtruct, bool, 1)
utest_exc(TranstructorInputError, ttor.transtruct, bool, 'maybe')
utest_exc(TranstructorInputError, ttor.transtruct, bool, 2)
utest_exc(TranstructorInputError, ttor.transtruct, bool, 2.5)
utest_exc(TranstructorInputError, ttor.transtruct, bool, None)

# bool is rejected for int and float, although it is an int subclass.
utest_exc(TranstructorInputError, ttor.transtruct, int, True)
utest_exc(TranstructorInputError, ttor.transtruct, int, False)
utest_exc(TranstructorInputError, ttor.transtruct, float, True)
utest_exc(TranstructorInputError, ttor.transtruct, float, False)

# Strings that spell booleans must not double-convert through bool into int/float.
utest_exc(TranstructorInputError, ttor.transtruct, int, 'True')
utest_exc(TranstructorInputError, ttor.transtruct, int, 'yes')
utest_exc(TranstructorInputError, ttor.transtruct, float, 'True')
utest_exc(TranstructorInputError, ttor.transtruct, float, 'yes')

# Genuine numeric strings still convert directly.
utest(1, ttor.transtruct, int, '1')
utest(1.0, ttor.transtruct, float, '1')


@dataclass
class DC1:
  a:int
  b:str

class NT1(NamedTuple):
  a:int
  b:str

NTU1 = namedtuple('NTU1', 'a b') # Untyped namedtuple.


dc1 = DC1(1, 'a')
nt1 = NT1(1, 'a')
ntu1 = NTU1(1, 'a')


utest(dc1, ttor.transtruct, DC1, nt1)
utest(dc1, ttor.transtruct, DC1, ntu1)

utest(nt1, ttor.transtruct, NT1, dc1)
utest(nt1, ttor.transtruct, NT1, ntu1)

utest(ntu1, ttor.transtruct, NTU1, dc1)
utest(ntu1, ttor.transtruct, NTU1, nt1)

# Positional sequence input.
utest(dc1, ttor.transtruct, DC1, [1, 'a'])
utest(nt1, ttor.transtruct, NT1, [1, 'a'])
utest(nt1, ttor.transtruct, NT1, (1, 'a'))
utest(ntu1, ttor.transtruct, NTU1, [1, 'a'])


utest([dc1], ttor.transtruct, list[DC1], [nt1])
utest([dc1], ttor.transtruct, list[DC1], [ntu1])

utest([nt1], ttor.transtruct, list[NT1], [dc1])
utest([nt1], ttor.transtruct, list[NT1], [ntu1])

utest([ntu1], ttor.transtruct, list[NTU1], [dc1])
utest([ntu1], ttor.transtruct, list[NTU1], [nt1])


utest({'a':1}, ttor.transtruct, dict[str,int], Counter({'a':1}))
utest({'a':1}, ttor.transtruct, dict[str,int], defaultdict(lambda: 0, {'a':1}))

# Counter: mapping input provides the counts; any other iterable provides elements to count.
utest(Counter({'a':1}), ttor.transtruct, Counter[str], {'a':'1'})
utest(Counter({'a':5, 'b':2}), ttor.transtruct, Counter[str], {'a':5, 'b':'2'})
utest(Counter({1:5}), ttor.transtruct, Counter[int], frozendict({'1':5}))
utest(Counter({'a':2, 'b':1}), ttor.transtruct, Counter[str], ['a', 'b', 'a'])
utest(Counter({1:2}), ttor.transtruct, Counter[int], ['1', 1])
utest_exc(TranstructorInputError, ttor.transtruct, Counter[str], {'a':'x'}) # Counts must convert to int.

utest(frozendict({'a':1}), ttor.transtruct, frozendict[str,int], {'a':'1'})
utest(frozendict({'a':1}), ttor.transtruct, frozendict[str,int], frozendict({'a':'1'}))


# Atom input (str, bytes, bytearray, memoryview) is never iterated to produce the elements of a collection.
class StrSub(str): pass

NTU0 = namedtuple('NTU0', 'a') # Untyped namedtuple with a single field.

@dataclass
class DC0:
  a:str

for _atom in ('ab', b'ab', bytearray(b'ab'), memoryview(b'ab'), StrSub('ab')):
  for _desired in (list[str], list[int], set[str], frozenset[str], Counter[str], tuple[str,...], tuple[str,str], tuple[int,int],
   dict[str,str], list, tuple, set, frozenset):
    utest_exc(TranstructorInputError, ttor.transtruct, _desired, _atom, _utest_label=f'atom input {type(_atom).__name__} for {_desired}')

utest_exc(TranstructorInputError, ttor.transtruct, list[list[str]], ['ab']) # The check applies at every depth.
utest_exc(TranstructorInputError, ttor.transtruct, dict[str,str], ['ab', 'cd']) # A two-character string is not a key-value pair.
utest({'a': 'b'}, ttor.transtruct, dict[str,str], [('a', 'b')])
utest_exc(TranstructorInputError, ttor.transtruct, dict, ['ab', 'cd']) # Bare dict checks pairs too.
utest_exc(TranstructorInputError, ttor.transtruct, frozendict, ['ab', 'cd'])
utest({'a': 'b'}, ttor.transtruct, dict, [('a', 'b')])
utest(Counter({'ab': 1}), ttor.transtruct, Counter, ['ab']) # Bare Counter takes elements, not pairs.
utest(['a', 'b'], ttor.transtruct, list[str], ('a', 'b'))
utest(bytearray(b'ab'), ttor.transtruct, bytearray, b'ab') # A desired atom type still constructs from atom input.

# deque converts its elements like the other element collections; the result is unbounded.
utest(deque([1, 2]), ttor.transtruct, deque[int], ['1', 2])
utest(deque([dc1]), ttor.transtruct, deque[DC1], [[1, 'a']])
utest(deque([1]), ttor.transtruct, deque[int], deque(['1'], maxlen=1))
utest(None, lambda: ttor.transtruct(deque[int], deque(['1'], maxlen=1)).maxlen)
utest_exc(TranstructorInputError, ttor.transtruct, deque[str], 'ab')
utest_exc(TranstructorInputError, ttor.transtruct, deque[str], {'a': 1})
utest_exc(TranstructorInputError, ttor.transtruct, deque[int], ['x'])
utest(deque, ttor.transtruct, type, 'deque')

# defaultdict: the default factory is the class of the value type.
@dataclass
class DCDefaults:
  a:int = 0

def _defaultdict_factory(desired:Any, val:Any) -> Any:
  result = ttor.transtruct(desired, val)
  return (type(result), result.default_factory, dict(result))

utest((defaultdict, int, {'a': 1}), _defaultdict_factory, defaultdict[str,int], {'a': '1'})
utest((defaultdict, list, {'a': ['x']}), _defaultdict_factory, defaultdict[str,list[str]], {'a': ['x']})
utest((defaultdict, set, {'a': {1}}), _defaultdict_factory, defaultdict[str,set[int]], [('a', ['1'])])
utest((defaultdict, tuple, {'a': (1,)}), _defaultdict_factory, defaultdict[str,tuple[int,...]], {'a': ['1']})
utest((defaultdict, DCDefaults, {'a': DCDefaults(1)}), _defaultdict_factory, defaultdict[str,DCDefaults], {'a': {'a': 1}})
utest((defaultdict, int, {'a': 1}), _defaultdict_factory, defaultdict[str,int], defaultdict(str, {'a': 1}),
  _utest_label='input default factory is ignored')
utest([], lambda: ttor.transtruct(defaultdict[str,list[str]], {})['missing'])

# A union value type with a None member defaults to None.
NoneType = type(None)
utest((defaultdict, NoneType, {'a': 1, 'b': None}), _defaultdict_factory, defaultdict[str,int|None], {'a': '1', 'b': None})
utest((defaultdict, NoneType, {'a': 'x'}), _defaultdict_factory, defaultdict[str,int|str|None], {'a': 'x'})
utest((defaultdict, NoneType, {'a': [1]}), _defaultdict_factory, defaultdict[str,list[int]|None], {'a': ['1']})
utest(None, lambda: ttor.transtruct(defaultdict[str,int|None], {})['missing'])
utest_exc(TranstructorInputError, ttor.transtruct, defaultdict[str,int], 'ab')
utest_exc(TranstructorInputError, ttor.transtruct, defaultdict[str,int], {'a': 'x'})

# The default factory is not called when the transtructor is built or when input is converted.
class CountsInstances:
  count:ClassVar[int] = 0
  def __init__(self) -> None: CountsInstances.count += 1

utest((defaultdict, CountsInstances, {}), _defaultdict_factory, defaultdict[str,CountsInstances], {})
utest_val(0, CountsInstances.count, desc='default factory not called')

class KeywordRequired:
  def __init__(self, *, a:int) -> None: self.a = a

utest_exc(TranstructorSchemaError, ttor.transtructor_for, defaultdict[str,KeywordRequired])

# Value types with no zero-argument class to call are rejected when the transtructor is built.
for _defaultdict_type in (defaultdict[str,int|str], defaultdict[str,Literal['a']], defaultdict[str,Any],
 defaultdict[str,tuple[int,int]], defaultdict[str,defaultdict[str,int]], defaultdict[str,DC1], defaultdict[str,date]):
  utest_exc(TranstructorSchemaError, ttor.transtructor_for, _defaultdict_type, _utest_label=f'no default factory for {_defaultdict_type}')

# A build failure hints at swapped arguments only when argument 1 does not have the shape of a type form.
type UnsupportedAlias = defaultdict[str,int|str]

@dataclass
class DCUnsupported:
  a:defaultdict[str,int|str]

def _build_failure_notes(desired:Any, val:Any) -> list[str]:
  try: Transtructor(strict=False, sensitive=True).transtruct(desired, val)
  except (TypeError, TranstructorSchemaError) as e: return list(getattr(e, '__notes__', ()))
  return ['<no exception>']

_swapped_note = ['transtruct argument 1 should be the desired type.']
utest(_swapped_note, _build_failure_notes, 1, int)
utest(_swapped_note, _build_failure_notes, {'a': 1}, DC1)
utest(_swapped_note, _build_failure_notes, ['a'], list[str])
utest([], _build_failure_notes, defaultdict[str,int|str], {})
utest([], _build_failure_notes, UnsupportedAlias, {})
utest([], _build_failure_notes, DCUnsupported, {})
utest([], _build_failure_notes, list[defaultdict[str,int|str]], [])

# Mapping input is rejected for collection types that are not mappings; the views of a mapping are accepted.
for _mapping in ({'a': 1, 'b': 2}, frozendict(a=1, b=2), Counter(a=1, b=2)):
  for _desired in (list[str], set[str], frozenset[str], tuple[str,...], tuple[str,str], list, tuple, set, frozenset):
    utest_exc(TranstructorInputError, ttor.transtruct, _desired, _mapping, _utest_label=f'mapping input {type(_mapping).__name__} for {_desired}')

utest(['a', 'b'], ttor.transtruct, list[str], {'a': 1, 'b': 2}.keys())
utest([1, 2], ttor.transtruct, list[int], {'a': '1', 'b': 2}.values())
utest([('a', 1), ('b', 2)], ttor.transtruct, list[tuple[str,int]], {'a': '1', 'b': 2}.items())
utest({'a', 'b'}, ttor.transtruct, set[str], {'a': 1, 'b': 2}.keys())
utest(['a'], ttor.transtruct, list, {'a': 1}.keys())
utest({'a': 1}, ttor.transtruct, dict, frozendict(a=1)) # Bare mapping classes still accept mappings.
utest(Counter(a=2), ttor.transtruct, Counter, {'a': 2})

# For struct-like desired types, atom input is a single positional argument.
utest(DC0('ab'), ttor.transtruct, DC0, 'ab')
utest_exc(TranstructorInputError, ttor.transtruct, DC0, StrSub('ab')) # The str field rejects a str subclass instance.
utest(NTU0('ab'), ttor.transtruct, NTU0, 'ab')
utest_exc(TranstructorInputError, ttor.transtruct, NTU1, 'ab')

# A prefigure registered for a generic collection type reshapes its input; the exact generic alias is the key.
# This is the explicit way to convert atom input.
prefigure_split_ttor = Transtructor(strict=False, sensitive=True)

@prefigure_split_ttor.prefigure(list[str])
def _prefigure_split(cls:TypeForm[Any], val:Any, ctx:Any) -> Any:
  return val.split(',') if isinstance(val, str) else val

utest(['a', 'b'], prefigure_split_ttor.transtruct, list[str], 'a,b')
utest(['a', 'b'], prefigure_split_ttor.transtruct, list[str], ['a', 'b'])
utest_exc(TranstructorInputError, prefigure_split_ttor.transtruct, list[int], '1,2') # No prefigure is registered for `list[int]`.


# None is a valid positional argument value; it does not end the arguments.
@dataclass
class DCOpt:
  a:int|None
  b:str = 'default'
  c:int = 0

utest(DCOpt(None, 'x', 5), ttor.transtruct, DCOpt, [None, 'x', 5])
utest(DCOpt(1, 'default', 0), ttor.transtruct, DCOpt, [1]) # Omitted trailing arguments take their defaults.
utest_exc(TranstructorInputError, ttor.transtruct, DCOpt, [1, None, 5]) # None is passed to the `str` field and rejected.
utest_exc(TranstructorInputError, ttor.transtruct, DCOpt, [1, 'x', 5, 6]) # Too many arguments.
utest((None, 'x'), ttor.transtruct, tuple[int|None,str], [None, 'x'])
utest(('x', None), ttor.transtruct, tuple[str,int|None], ['x', None])
utest_exc(TranstructorInputError, ttor.transtruct, tuple[int|None,str], [None]) # Too few arguments.
utest_exc(TranstructorInputError, ttor.transtruct, tuple[int|None,str], [None, 'x', None]) # Too many arguments.


# A prefigure can be registered for a union form.
prefigure_union_ttor = Transtructor(strict=False, sensitive=True)

@prefigure_union_ttor.prefigure(int|None)
def _prefigure_na(cls:TypeForm[Any], val:Any, ctx:Any) -> Any:
  return None if val == 'NA' else val

utest(None, prefigure_union_ttor.transtruct, int|None, 'NA')
utest(1, prefigure_union_ttor.transtruct, int|None, '1')
utest([None, 1], prefigure_union_ttor.transtruct, list[int|None], ['NA', '1'])


# Primitive conversion does not consult prefigures, so registering one for a primitive type is an error.
for _primitive in (Any, bool, bytes, float, int, None, object, str, type):
  utest_exc(TypeError, prefigure_union_ttor.prefigure, _primitive, _utest_label=f'prefigure for primitive {_primitive}')


# A selector registered for a generic collection type is found; the exact generic alias is the key.
alias_selector_ttor = Transtructor(strict=False, sensitive=True)
alias_selector_calls:list[Any] = []

@alias_selector_ttor.selector(list[str])
def _select_list_str(T:Any, val:Any, ctx:Any) -> Any:
  alias_selector_calls.append(T)
  return T

utest(['a'], alias_selector_ttor.transtruct, list[str], ['a'])
utest([1], alias_selector_ttor.transtruct, list[int], ['1'])
utest_val([list[str]], alias_selector_calls, desc='selector called only for list[str]')


# A failing element inside a container notes its locus on the exception: the zero-based index for iterables,
# the entry index for dicts, and the field name for annotated classes.

def _locus_notes(desired:Any, val:Any) -> list[str]:
  '''
  Transtruct and return the locus notes of the raised exception chain; transtruct is expected to fail.
  The `desired`/`received type` notes added by `try_transtruct` are excluded.
  '''
  try: ttor.transtruct(desired, val)
  except Exception as e:
    notes:list[str] = []
    exc:BaseException|None = e
    while exc is not None:
      notes.extend(n for n in getattr(exc, '__notes__', ()) if 'desired: ' not in n)
      exc = exc.__cause__
    return notes
  return ['<no exception>']

utest(['note: element 1 of list[int]'], _locus_notes, list[int], ['0', 'x'], _utest_label='list element note')
utest(['note: element 0 of set[int]'], _locus_notes, set[int], ['x'], _utest_label='set element note')
utest(['note: element 2 of tuple[int, ...]'], _locus_notes, tuple[int,...], ('0', '1', 'x'),
  _utest_label='seq tuple element note')
utest(['note: element 1 of tuple[int, str]'], _locus_notes, tuple[int,str], ('0', 1), _utest_label='fixed tuple element note')

# Nested containers accumulate notes from innermost to outermost.
utest(['note: element 1 of list[int]', 'note: element 2 of list[list[int]]'], _locus_notes, list[list[int]],
  [['0'], ['1'], ['2', 'x']], _utest_label='nested list element notes')

# Dict failures identify the entry index and whether the key or value failed.
utest(['note: key at entry 0 of dict[str, int]'], _locus_notes, dict[str,int], {0: 1}, _utest_label='dict key note')
utest(['note: value at entry 0 of dict[str, int]'], _locus_notes, dict[str,int], {'a': 'x'}, _utest_label='dict value note')

def _failure_message(desired:Any, val:Any) -> str:
  'Transtruct and return the message of the raised exception; transtruct is expected to fail.'
  try: ttor.transtruct(desired, val)
  except Exception as e: return str(e)
  return '<no exception>'

# A dict entry failure propagates unchanged; a failure of the dict constructor itself is reduced to its class name.
utest("invalid int; expected: <class 'int'>; received type: str", _failure_message, dict[str,int], {'a': 'x'})
utest('expected a key-value pair at entry 1; expected: dict[str, int]; received type: tuple',
  _failure_message, dict[str,int], [('a', 1), ('b', 2, 3)])
utest('expected a key-value pair at entry 0; expected: dict[str, int]; received type: int', _failure_message, dict[str,int], [1])
utest('conversion raised TypeError; expected: dict[object, int]; received type: list', _failure_message, dict[object,int],
  [([], 1)], _utest_label='unhashable key')
utest("expected a key-value pair at entry 0; expected: <class 'dict'>; received type: str", _failure_message, dict, ['ab'])
utest("expected a key-value pair at entry 0; expected: <class 'dict'>; received type: int", _failure_message, dict, [1],
  _utest_label='bare dict reports a non-pair element like dict[K,V] does')

# Annotated class fields note the field name for mapping input, or the argument index and field name for positional input.
utest([f"note: field 'a' of {DC1}"], _locus_notes, DC1, {'a': 'x', 'b': 'b'}, _utest_label='class mapping field note')
utest([f"note: argument 0 (field 'a') of {DC1}"], _locus_notes, DC1, ['x', 'b'], _utest_label='class positional field note')


@dataclass
class SecretContainer:
  secret:SecretStr
  count:int


def _failure_text(desired:Any, val:Any, transtructor:Transtructor=ttor) -> str:
  try: transtructor.transtruct(desired, val)
  except Exception as e:
    return ''.join(format_exception(e))
  raise AssertionError('Expected conversion to fail.')


private_input = 'private-person@example.test'
secret_failure_text = _failure_text(SecretContainer, {'secret': private_input, 'count': private_input})
utest_val(False, private_input in secret_failure_text, desc='secret and ordinary input absent from traceback')
utest_val(True, "field 'count'" in secret_failure_text, desc='declared field remains visible')
utest_val(True, 'received type: str' in secret_failure_text, desc='input type remains visible')

for scalar_type in (int, float, bool, bytes, None, date, datetime, time, type, Literal['allowed']):
  utest_val(False, private_input in _failure_text(scalar_type, private_input), desc=f'private scalar absent for {scalar_type}')
for desired, val in ((str, [private_input]), (list[int], [private_input]), (tuple[int,...], [private_input]),
  (dict[str,int], {private_input: private_input}), (dict[int,str], {private_input: private_input}),
  (DC1, {'a': private_input, 'b': private_input}), (DC1, [private_input, private_input])):
  utest_val(False, private_input in _failure_text(desired, val), desc=f'private nested input absent for {desired}')
utest_val(False, private_input in _failure_text(DC1, {private_input: 1}, Transtructor(strict=True, sensitive=True)),
  desc='unknown field name absent')


class RejectInput:
  def __init__(self, val:Any) -> None:
    error = ValueError(val)
    error.add_note(str(val))
    raise error


utest_val(False, private_input in _failure_text(RejectInput, private_input), desc='constructor message and notes suppressed')


class UnprintableInput:
  def __repr__(self) -> str: raise AssertionError('Input repr must not be called.')


utest_val(True, 'received type: UnprintableInput' in _failure_text(str, UnprintableInput()),
  desc='diagnostics do not call input repr')

callback_ttor = Transtructor(strict=False, sensitive=True)


@callback_ttor.prefigure(RejectInput)
def _reject_prefigure(desired:Any, val:Any, ctx:Any) -> Any:
  raise ValueError(val)


utest_val(False, private_input in _failure_text(RejectInput, private_input, callback_ttor),
  desc='prefigure message suppressed')

selector_ttor = Transtructor(strict=False, sensitive=True)


@selector_ttor.selector(RejectInput)
def _reject_selector(desired:Any, val:Any, ctx:Any) -> Any:
  raise ValueError(val)


utest_val(False, private_input in _failure_text(RejectInput, private_input, selector_ttor),
  desc='selector message suppressed')


# A prefigure or selector may raise the input error class to reject input with a reason of its own, which is shown.
public_error_ttor = Transtructor(strict=False, sensitive=True)


@public_error_ttor.prefigure(RejectInput)
def _reject_public_error(desired:Any, val:Any, ctx:Any) -> Any:
  raise TranstructorInputError('rejected by the prefigure', desired, val)


utest_val(True, 'rejected by the prefigure' in _failure_text(list[RejectInput], [private_input], public_error_ttor),
  desc='callback input error reason is shown')
utest_val(True, 'element 0 of list' in _failure_text(list[RejectInput], [private_input], public_error_ttor),
  desc='callback input error gains notes')
utest_exc(TranstructorInputError, ttor.transtruct, dict[str,int], {'key': private_input})

utest(0, ttor.transtruct, int|str|None, 0)
utest('0', ttor.transtruct, int|str|None, '0')
utest(None, ttor.transtruct, int|str|None, None)

# Union members are validated: a primitive value must be exactly of a primitive member class to pass through.
utest_exc(TranstructorInputError, ttor.transtruct, int|str|None, 0.5)
utest_exc(TranstructorInputError, ttor.transtruct, int|str|None, True) # bool is an int subclass, but not an int member.
utest(True, ttor.transtruct, bool|str, True)
utest(True, ttor.transtruct, Any|None, True) # Any accepts every value.


class CustomInit:
  'Custom __init__ with parameters that differ from class-level annotations; transtruct uses the __init__ annotations.'

  data:dict[str,int]

  def __init__(self, key:str, val:int) -> None:
    self.data = {key: val}

  def __eq__(self, other:object) -> bool:
    return isinstance(other, CustomInit) and self.data == other.data

  def __repr__(self) -> str:
    return f'CustomInit({self.data!r})'


utest(CustomInit(key='a', val=1), ttor.transtruct, CustomInit, {'key': 'a', 'val': 1})


class BareAnnotated:
  'Annotation-only class with no custom __init__ or __new__; transtruct instantiates it and sets attributes directly.'

  x:int
  y:int
  note:str = 'default'

  def __eq__(self, other:object) -> bool:
    return isinstance(other, BareAnnotated) and (self.x, self.y, self.note) == (other.x, other.y, other.note)

  def __repr__(self) -> str:
    return f'BareAnnotated(x={self.x!r}, y={self.y!r}, note={self.note!r})'


def _bare_annotated(x:int, y:int, note:str='default') -> BareAnnotated:
  b = BareAnnotated()
  b.x = x
  b.y = y
  b.note = note
  return b


utest(_bare_annotated(1, 2), ttor.transtruct, BareAnnotated, {'x': 1, 'y': '2'})
utest(_bare_annotated(1, 2, 'hi'), ttor.transtruct, BareAnnotated, {'x': 1, 'y': 2, 'note': 'hi'})
utest(_bare_annotated(1, 2), ttor.transtruct, BareAnnotated, [1, 2]) # Positional sequence fills annotations in order.

# A missing key with no class-level default raises TranstructorInputError.
utest_exc(TranstructorInputError, ttor.transtruct, BareAnnotated, {'x': 1})


# Strict mode: unrecognized keys in mapping input raise TranstructorInputError; lax mode ignores them.

strict_ttor = Transtructor(strict=True, sensitive=True)

utest(DC1(1, 'a'), ttor.transtruct, DC1, {'a': 1, 'b': 'a', 'extra': 0}) # Lax: extra key is ignored.
utest_exc(TranstructorInputError, strict_ttor.transtruct, DC1, {'a': 1, 'b': 'a', 'extra': 0})
utest_exc(TranstructorInputError, strict_ttor.transtruct, NT1, {'a': 1, 'b': 'a', 'extra': 0})
utest_exc(TranstructorInputError, strict_ttor.transtruct, BareAnnotated, {'x': 1, 'y': 2, 'extra': 0})

# Strict mode still accepts exactly matching keys.
utest(DC1(1, 'a'), strict_ttor.transtruct, DC1, {'a': 1, 'b': 'a'})
utest(NT1(1, 'a'), strict_ttor.transtruct, NT1, {'a': 1, 'b': 'a'})
utest(_bare_annotated(1, 2), strict_ttor.transtruct, BareAnnotated, {'x': 1, 'y': 2})


# Underscore-prefixed annotations are constructible fields like any other; use ClassVar to exclude internal state.

@dataclass
class DCU:
  _a:int
  b:str

utest(DCU(1, 'x'), ttor.transtruct, DCU, {'_a': 1, 'b': 'x'})
utest(DCU(1, 'x'), strict_ttor.transtruct, DCU, {'_a': 1, 'b': 'x'})


class UnderscoreInit:
  'Custom __init__ with an underscore-prefixed parameter.'

  def __init__(self, _key:str, val:int) -> None:
    self.data = {_key: val}

  def __eq__(self, other:object) -> bool:
    return isinstance(other, UnderscoreInit) and self.data == other.data

  def __repr__(self) -> str:
    return f'UnderscoreInit({self.data!r})'


utest(UnderscoreInit(_key='a', val=1), ttor.transtruct, UnderscoreInit, {'_key': 'a', 'val': 1})
utest(UnderscoreInit(_key='a', val=1), strict_ttor.transtruct, UnderscoreInit, {'_key': 'a', 'val': 1})


class BareUnderscore:
  'Annotation-only class with an underscore field; it is constructible, and absent input falls back to the class default.'

  x:int
  _hidden:int = 0

  def __eq__(self, other:object) -> bool:
    return isinstance(other, BareUnderscore) and (self.x, self._hidden) == (other.x, other._hidden)

  def __repr__(self) -> str:
    return f'BareUnderscore(x={self.x!r}, _hidden={self._hidden!r})'


def _bare_underscore(x:int, _hidden:int=0) -> BareUnderscore:
  b = BareUnderscore()
  b.x = x
  b._hidden = _hidden
  return b

utest(_bare_underscore(1, 3), ttor.transtruct, BareUnderscore, {'x': 1, '_hidden': 3})
utest(_bare_underscore(1, 3), strict_ttor.transtruct, BareUnderscore, {'x': 1, '_hidden': 3})
utest(_bare_underscore(1), ttor.transtruct, BareUnderscore, {'x': 1}) # Absent underscore field uses the class default.


class BareClassVar:
  'A ClassVar annotation is excluded from transtruction: never settable from input, unrecognized in strict mode.'

  x:int
  _registry:ClassVar[dict[str,int]] = {}

  def __eq__(self, other:object) -> bool:
    return isinstance(other, BareClassVar) and self.x == other.x

  def __repr__(self) -> str:
    return f'BareClassVar(x={self.x!r})'


def _bare_class_var(x:int) -> BareClassVar:
  b = BareClassVar()
  b.x = x
  return b

utest(_bare_class_var(1), ttor.transtruct, BareClassVar, {'x': 1, '_registry': {'a': 1}}) # Lax: ClassVar key is ignored.
utest_exc(TranstructorInputError, strict_ttor.transtruct, BareClassVar, {'x': 1, '_registry': {'a': 1}})
utest({}, lambda: BareClassVar._registry) # The class-level value is untouched.


# Scalar date/datetime/time types: parse isoformat strings by default.
utest(date(2026, 12, 31), ttor.transtruct, date, '2026-12-31')
utest(datetime(2026, 12, 31, 12, 30), ttor.transtruct, datetime, '2026-12-31T12:30:00')
utest(time(12, 30), ttor.transtruct, time, '12:30:00')

# Already-typed values pass through.
utest(date(2026, 12, 31), ttor.transtruct, date, date(2026, 12, 31))
utest(datetime(2026, 12, 31, 12, 30), ttor.transtruct, datetime, datetime(2026, 12, 31, 12, 30))
utest(time(12, 30), ttor.transtruct, time, time(12, 30))

# A datetime is truncated to a pure date (datetime is a date subclass).
utest(date(2026, 12, 31), ttor.transtruct, date, datetime(2026, 12, 31, 12, 30))

# Unparseable strings are rejected.
utest_exc(TranstructorInputError, ttor.transtruct, date, 'not-a-date')

# Non-string, non-temporal inputs are rejected before reaching fromisoformat.
utest_exc(TranstructorInputError, ttor.transtruct, date, 123)
utest_exc(TranstructorInputError, ttor.transtruct, datetime, 123)
utest_exc(TranstructorInputError, ttor.transtruct, time, 123)

# Scalars compose inside collections and optionals.
utest([date(2026, 12, 30), date(2026, 12, 31)], ttor.transtruct, list[date], ['2026-12-30', '2026-12-31'])
utest(date(2026, 12, 31), ttor.transtruct, date|None, '2026-12-31')
utest(None, ttor.transtruct, date|None, None)


# A prefigure can override the default scalar format; it reshapes the raw input before the default parser runs.
prefigure_date_ttor = Transtructor(strict=False, sensitive=True)

@prefigure_date_ttor.prefigure(date)
def _prefigure_us_date(cls:TypeForm[Any], val:Any, ctx:Any) -> Any:
  if isinstance(val, str): # Reshape 'MM/DD/YYYY' into an isoformat string for the default parser.
    month, day, year = val.split('/')
    return f'{year}-{month}-{day}'
  return val

utest(date(2026, 12, 31), prefigure_date_ttor.transtruct, date, '12/31/2026')
# The prefigure applies tree-wide to every `date` element.
utest([date(2026, 12, 30), date(2026, 12, 31)], prefigure_date_ttor.transtruct, list[date], ['12/30/2026', '12/31/2026'])


# TypeForm support: Literal types, None shorthand, `type X = ...` aliases and Annotated wrappers.

# Literal: exact members match directly; other inputs are coerced to a member type and must then match a member value.
utest('n', ttor.transtruct, Literal['n', 's'], 'n')
utest_exc(TranstructorInputError, ttor.transtruct, Literal['n', 's'], 'x')
utest(1, ttor.transtruct, Literal[1, 2], 1)
utest(1, ttor.transtruct, Literal[1, 2], '1')
utest_exc(TranstructorInputError, ttor.transtruct, Literal[1, 2], '3')
utest(True, ttor.transtruct, Literal[True], 'true')
utest_exc(TranstructorInputError, ttor.transtruct, Literal[1, 2], True) # Per PEP 586 True is not a member of Literal[1].
utest(None, ttor.transtruct, Literal['n', None], None) # None is permitted in Literal.

# None is shorthand for NoneType.
utest(None, ttor.transtruct, None, None)
utest_exc(TranstructorInputError, ttor.transtruct, None, 0)

# Annotated delegates to the underlying type.
utest(1, ttor.transtruct, Annotated[int, 'meta'], '1')

# Aliases are unwrapped, at the top level and nested.
type Direction = Literal['n', 's', 'e', 'w']
type IntList = list[int]
type AnnotatedInt = Annotated[int, 'meta']
type OptDirection = Direction|None

utest('n', ttor.transtruct, Direction, 'n')
utest_exc(TranstructorInputError, ttor.transtruct, Direction, 'x')
utest([1, 2], ttor.transtruct, IntList, ['1', 2])
utest(1, ttor.transtruct, AnnotatedInt, '1')
utest('n', ttor.transtruct, OptDirection, 'n')
utest(None, ttor.transtruct, OptDirection, None)

# Literal nested in generics and unions.
utest(['n', 's'], ttor.transtruct, list[Literal['n', 's']], ['n', 's'])
utest('n', ttor.transtruct, Literal['n', 's']|None, 'n')
utest(None, ttor.transtruct, Literal['n', 's']|None, None)

# A Literal member of a union validates values that do not match a primitive member.
utest(5, ttor.transtruct, Literal['n', 's']|int, 5)
utest('n', ttor.transtruct, Literal['n', 's']|int, 'n')
utest_exc(TranstructorInputError, ttor.transtruct, Literal['n', 's']|int, 'x')


@dataclass
class Move:
  direction:Direction
  dist:int

utest(Move('n', 2), ttor.transtruct, Move, {'direction': 'n', 'dist': '2'}) # Alias field type resolves through the annotation.
utest_exc(TranstructorInputError, ttor.transtruct, Move, {'direction': 'x', 'dist': '2'})


# Unions with more than one non-primitive member require a selector, keyed on the union of the non-primitive members.

@dataclass
class Circle:
  radius:float


@dataclass
class Rect:
  w:float
  h:float


shape_ttor = Transtructor(strict=False, sensitive=True)

@shape_ttor.selector(Circle|Rect)
def _select_shape(T:Any, val:Any, ctx:Any) -> Any:
  return Circle if 'radius' in val else Rect


utest(Circle(1.5), shape_ttor.transtruct, Circle|Rect, {'radius': '1.5'})
utest(Rect(1.0, 2.0), shape_ttor.transtruct, Circle|Rect, {'w': 1, 'h': '2'})
utest([Circle(1.0), Rect(1.0, 2.0)], shape_ttor.transtruct, list[Circle|Rect], [{'radius': 1}, {'w': 1, 'h': 2}])

# The lookup key is the union of the non-primitive members, so wider unions with primitive members are also served.
utest(None, shape_ttor.transtruct, Circle|Rect|None, None)
utest(Circle(1.0), shape_ttor.transtruct, Circle|Rect|None, {'radius': 1})
utest('name', shape_ttor.transtruct, Circle|Rect|str, 'name')
utest(Rect(1.0, 2.0), shape_ttor.transtruct, Circle|Rect|str, {'w': 1, 'h': 2})

# Without a registered selector, a union with multiple non-primitive members fails at transtructor construction.
utest_exc(TranstructorSchemaError, ttor.transtruct, Circle|Rect, {'radius': 1})

# A selector that returns a non-member raises a schema error for each offending value, not an input error.
bad_shape_ttor = Transtructor(strict=False, sensitive=True)

@bad_shape_ttor.selector(Circle|Rect)
def _select_bad(T:Any, val:Any, ctx:Any) -> Any:
  return str

utest_exc(TranstructorSelectorError, bad_shape_ttor.transtruct, Circle|Rect, {'radius': 1}) # Via the selector refinement path.
utest_exc(TranstructorSelectorError, bad_shape_ttor.transtruct, Circle|Rect|None, {'radius': 1}) # Via the union residue path.


# Callable type forms: callable values pass through unaltered; non-callable values are rejected.

def _double(n:int) -> int: return n * 2

utest(_double, ttor.transtruct, Callable[[int],int], _double)
utest(len, ttor.transtruct, Callable[[Any],int], len)
utest(int, ttor.transtruct, Callable[[Any],int], int) # A class is callable.
utest_exc(TranstructorInputError, ttor.transtruct, Callable[[int],int], 'double')
utest_exc(TranstructorInputError, ttor.transtruct, Callable[[int],int], 42)
utest_exc(TranstructorInputError, ttor.transtruct, Callable[[int],int], {'n': 1})


# A callable field of a class is validated like any other field, so soft input cannot fill it with a non-callable.

@dataclass
class Hook:
  name:str
  fn:Callable[[int],int]


utest(Hook('h', _double), ttor.transtruct, Hook, {'name': 'h', 'fn': _double})
utest_exc(TranstructorInputError, ttor.transtruct, Hook, {'name': 'h', 'fn': 'pwn'})


# `type[T]` converts a type name like bare `type`, then requires the result to be a subclass of T.

utest(int, ttor.transtruct, type, 'int')
utest(int, ttor.transtruct, type[int], 'int')
utest(bool, ttor.transtruct, type[int], 'bool') # bool is an int subclass.
utest(int, ttor.transtruct, type[int], int) # A class value passes through the name lookup.
utest(str, ttor.transtruct, type[Any], 'str') # An Any bound is not checked.
utest_exc(TranstructorInputError, ttor.transtruct, type[int], 'str') # Not a subclass of int.
utest_exc(TranstructorInputError, ttor.transtruct, type[int], str)
utest_exc(TranstructorInputError, ttor.transtruct, type[int], 'nonsense') # Not a known type name.


# `blank_to_none=True` declares a string-only source: the empty string transtructs to None for any union with a None member,
# unless another member accepts the empty string as it is.

blank_ttor = Transtructor(strict=False, sensitive=True, blank_to_none=True)
blank_shape_ttor = shape_ttor.derive(blank_to_none=True) # A derived transtructor shares the selectors of its origin.

utest(None, blank_ttor.transtruct, datetime|None, '')
utest(datetime(2026, 1, 2), blank_ttor.transtruct, datetime|None, '2026-01-02')
utest(None, blank_ttor.transtruct, date|None, '')
utest(None, blank_ttor.transtruct, int|None, '')
utest(None, blank_ttor.transtruct, bool|None, '') # Takes precedence over the blank-is-False bool rule.
# A value that is already a member of the desired union passes through unchanged.
utest('', blank_ttor.transtruct, str|None, '')
utest('', blank_ttor.transtruct, int|str|None, '')
utest('', blank_ttor.transtruct, Literal['a', '']|None, '')
utest('', blank_ttor.transtruct, Any|None, '')
utest(None, blank_ttor.transtruct, Literal['a']|None, '')
utest(None, blank_shape_ttor.transtruct, Circle|Rect|None, '') # The union selector path.
utest(' ', blank_ttor.transtruct, str|None, ' ') # Only the empty string is blank.

# Types without a None member are unaffected.
utest('', blank_ttor.transtruct, str, '')
utest('', blank_ttor.transtruct, int|str, '')
utest(False, blank_ttor.transtruct, bool, '')
utest_exc(TranstructorInputError, blank_ttor.transtruct, int, '')
utest_exc(TranstructorInputError, blank_ttor.transtruct, datetime, '')

# A transtructor without `blank_to_none` keeps the empty string distinct from None.
utest_exc(TranstructorInputError, ttor.transtruct, datetime|None, '')
utest_exc(TranstructorInputError, ttor.transtruct, int|None, '')
utest('', ttor.transtruct, str|None, '')
utest('', ttor.transtruct, int|str|None, '')
utest_exc(TranstructorInputError, shape_ttor.transtruct, Circle|Rect|None, '')

# The flag reaches optionals nested in every container kind.

@dataclass
class Span:
  start:date|None
  count:int|None
  label:str


class BareSpan:
  start:date|None


class SpanNT(NamedTuple):
  start:date|None
  num:int|None


utest([1, None, 3], blank_ttor.transtruct, list[int|None], ['1', '', '3'])
utest({1, None}, blank_ttor.transtruct, set[int|None], ['1', ''])
utest({'a': 1, 'b': None}, blank_ttor.transtruct, dict[str,int|None], {'a': '1', 'b': ''})
utest((1, None), blank_ttor.transtruct, tuple[int|None,...], ['1', ''])
utest((None, ''), blank_ttor.transtruct, tuple[int|None,str], ['', ''])
utest(Span(None, None, ''), blank_ttor.transtruct, Span, {'start': '', 'count': '', 'label': ''})
utest(Span(None, 2, 'x'), blank_ttor.transtruct, Span, ['', '2', 'x']) # Positional, e.g. a CSV row.
utest(SpanNT(None, None), blank_ttor.transtruct, SpanNT, {'start': '', 'num': ''})
utest([Span(None, None, '')], blank_ttor.transtruct, list[Span], [['', '', '']])
utest_val(None, blank_ttor.transtruct(BareSpan, {'start': ''}).start)
utest_exc(TranstructorInputError, ttor.transtruct, list[int|None], ['1', ''])
utest_exc(TranstructorInputError, ttor.transtruct, Span, {'start': '', 'count': '', 'label': ''})


# The flag reaches types constructed via a class selector, which resolves its transtructor at call time.

@dataclass
class Event:
  kind:str


@dataclass
class Meeting(Event):
  end:date|None


blank_selector_ttor = Transtructor(strict=False, sensitive=True, blank_to_none=True)

@blank_selector_ttor.selector(Event)
def _select_event(T:Any, val:Any, ctx:Any) -> Any:
  return Meeting


utest(Meeting('m', None), blank_selector_ttor.transtruct, Event, {'kind': 'm', 'end': ''})
utest([Meeting('m', None)], blank_selector_ttor.transtruct, list[Event], [{'kind': 'm', 'end': ''}])
utest_exc(TranstructorInputError, blank_selector_ttor.derive(blank_to_none=False).transtruct, Event, {'kind': 'm', 'end': ''})

# `derive` keeps the options that are not given and shares the registration tables.
_derived_ttor = strict_ttor.derive(blank_to_none=True)
utest_val((True, True), (_derived_ttor.strict, _derived_ttor.blank_to_none), desc='derived options')
utest_val((True, False), (strict_ttor.strict, strict_ttor.blank_to_none), desc='origin options are unchanged')

# A registration through either transtructor applies to both.
_sharing_origin_ttor = Transtructor(strict=False, sensitive=True)
_sharing_derived_ttor = _sharing_origin_ttor.derive(strict=True)
_sharing_selector_calls:list[Any] = []

@_sharing_derived_ttor.prefigure(DC1)
def _prefigure_shared(T:Any, val:Any, ctx:Any) -> Any:
  return {'a': val, 'b': 'shared'}

@_sharing_origin_ttor.selector(DC1)
def _select_shared(T:Any, val:Any, ctx:Any) -> Any:
  _sharing_selector_calls.append(val)
  return T

utest(DC1(1, 'shared'), _sharing_origin_ttor.transtruct, DC1, 1)
utest(DC1(2, 'shared'), _sharing_derived_ttor.transtruct, DC1, 2)
utest_val([1, 2], _sharing_selector_calls, desc='selector registered through the origin is called by both transtructors')


# A domain type passes a member through unchanged, including an instance of a subclass.

@dataclass(frozen=True)
class Point2:
  x:int
  y:int

@dataclass(frozen=True)
class Point3(Point2):
  z:int

class Pair(NamedTuple):
  a:int
  b:int

class LabeledPair(Pair):
  def label(self) -> str: return f'{self.a}-{self.b}'

class Plain:
  pass

class PlainSub(Plain):
  pass

_p3 = Point3(1, 2, 3)
_lp = LabeledPair(1, 2)
_ps = PlainSub()
for _ttor in (Transtructor(strict=False, sensitive=True), Transtructor(strict=True, sensitive=True)):
  utest_val(True, _ttor.transtruct(Point2, _p3) is _p3, desc='dataclass subclass instance passes through')
  utest_val(True, _ttor.transtruct(Point2|None, _p3) is _p3, desc='optional dataclass subclass instance passes through')
  utest_val(True, _ttor.transtruct(list[Point2], [_p3])[0] is _p3, desc='dataclass subclass element passes through')
  utest_val(True, _ttor.transtruct(Pair, _lp) is _lp, desc='NamedTuple subclass instance passes through')
  utest_val(True, _ttor.transtruct(Plain, _ps) is _ps, desc='unannotated class subclass instance passes through')


# A standard collection class always produces exactly that class; a subclass instance is rebuilt from its elements.

class ListSub(list): pass

for _std_desired, _std_input, _std_expected in (
  (list, ListSub([1]), [1]),
  (list[int], ListSub([1]), [1]),
  (dict[str,int], OrderedDict(a=1), {'a': 1}),
  (dict[str,int], defaultdict(int, a=1), {'a': 1}),
  (dict[str,int], Counter(a=1), {'a': 1}),
  (tuple[int,int], Pair(1, 2), (1, 2)),
):
  _std_result = ttor.transtruct(_std_desired, _std_input)
  utest_val(_std_expected, _std_result, desc=f'{_std_desired} from {type(_std_input).__name__}')
  utest(type(_std_expected), type, _std_result)


# A standard scalar type produces exactly the declared class; an instance of a strict subclass of a standard scalar is rejected.

class IntSub(int): pass

class FloatSub(float): pass

class BytesSub(bytes): pass

class DateSub(date): pass

class DatetimeSub(datetime): pass

class Level(IntEnum):
  low = 1

class Mode(StrEnum):
  on = 'on'

for _sub_desired, _sub_input in (
  (int, IntSub(3)), (int, Level.low), (bool, Level.low), (float, FloatSub(1.5)), (float, IntSub(3)),
  (str, StrSub('a')), (str, Mode.on), (int, StrSub('3')), (bytes, BytesSub(b'a')),
  (date, DateSub(2026, 1, 2)), (datetime, DatetimeSub(2026, 1, 2)), (date, DatetimeSub(2026, 1, 2)),
  (datetime, StrSub('2026-01-02')), (int|None, Level.low), (list[int], [Level.low]),
):
  utest_exc(TranstructorInputError, ttor.transtruct, _sub_desired, _sub_input)

utest_exc(TranstructorInputError, ttor.transtruct, int|str, Mode.on)
utest_exc(TranstructorInputError, ttor.transtruct, dict[str,int], {Mode.on: 1})

# Exact values pass through as the same object.
_exact_cases:list[tuple[TypeForm[Any],Any]] = [(int, 3), (float, 1.5), (str, 'a'), (bytes, b'a'), (date, date(2026, 1, 2)),
  (datetime, datetime(2026, 1, 2, 3)), (time, time(1)), (int|str, 'a'), (int|None, 3)]
for _exact_desired, _exact_input in _exact_cases:
  utest_val(True, ttor.transtruct(_exact_desired, _exact_input) is _exact_input, desc=f'{_exact_desired} passes through')

utest(date(2026, 1, 2), ttor.transtruct, date, datetime(2026, 1, 2, 3, 4)) # A datetime is truncated to a date.
utest(3.0, ttor.transtruct, float, 3) # An int converts to a float.


# Every input failure raises TranstructorInputError, whatever the desired type and the shape of the input.

@dataclass
class Positive:
  x:int
  def __post_init__(self) -> None:
    if self.x < 0: raise ValueError(f'negative: {self.x}')

@dataclass
class Positives:
  items:list[Positive]
  by_name:dict[str,Positive]


def _failure(desired:Any, val:Any, transtructor:Transtructor=ttor) -> TranstructorInputError:
  'Transtruct and return the raised input error; transtruct is expected to fail.'
  try: transtructor.transtruct(desired, val)
  except TranstructorInputError as e: return e
  raise AssertionError('Expected conversion to fail.')


def _failure_facts(desired:Any, val:Any, transtructor:Transtructor=ttor) -> tuple[Any,...]:
  e = _failure(desired, val, transtructor)
  return (e.path, e.reason, e.desired_type, e.received_type, e.cause_type)


# The structured fields describe the point of failure; the path leads to it from the outermost desired type.
utest(((), 'invalid int', int, str, ValueError), _failure_facts, int, 'x')
utest(((), 'invalid int', int, NoneType, TypeError), _failure_facts, int, None)
utest(((), 'input type is not accepted', int, bool, None), _failure_facts, int, True)
utest(((1,), 'invalid int', int, str, ValueError), _failure_facts, list[int], ['0', 'x'])
utest(((0, 1), 'input type is not accepted', str, int, None), _failure_facts, list[tuple[int,str]], [(0, 1)])
utest(((EntryKey(0),), 'input type is not accepted', str, int, None), _failure_facts, dict[str,int], {0: 1})
utest(((EntryVal(1),), 'invalid int', int, str, ValueError), _failure_facts, dict[str,int], {'a': 1, 'b': 'x'})
utest((('items', 1, 'x'), 'invalid int', int, str, ValueError), _failure_facts, Positives,
  {'items': [{'x': 1}, {'x': 'a'}], 'by_name': {}})
utest((('by_name', EntryVal(0), 'x'), 'invalid int', int, str, ValueError), _failure_facts, Positives,
  {'items': [], 'by_name': {'k': ['a']}}, _utest_label='positional field step is the field name')

# A constructor failure is the same error for mapping and positional input; only the class of the original is kept.
utest(((), 'constructor raised ValueError', Positive, dict, ValueError), _failure_facts, Positive, {'x': -1})
utest(((), 'constructor raised ValueError', Positive, list, ValueError), _failure_facts, Positive, [-1])
utest(((), 'constructor raised TypeError', Positive, dict, TypeError), _failure_facts, Positive, {})
utest((('items', 0), 'constructor raised ValueError', Positive, dict, ValueError), _failure_facts, Positives,
  {'items': [{'x': -1}], 'by_name': {}})

# The notes of a nested failure survive every container kind, including dict.
utest(["note: field 'x' of " + str(Positive), 'note: value at entry 0 of dict[str, __main__.Positive]',
  "note: field 'by_name' of " + str(Positives)], _locus_notes, Positives, {'items': [], 'by_name': {'k': {'x': 'a'}}})

# Callback exceptions are replaced; the original is suppressed but remains the context, as `from None` leaves it.
utest(((), 'conversion raised ValueError', RejectInput, str, ValueError), _failure_facts, RejectInput, private_input, callback_ttor)
utest(((), 'conversion raised ValueError', RejectInput, str, ValueError), _failure_facts, RejectInput, private_input, selector_ttor)
utest_val(None, _failure(RejectInput, private_input, callback_ttor).__cause__, desc='callback exception is not the cause')
utest_val(True, _failure(RejectInput, private_input, callback_ttor).__suppress_context__, desc='callback exception is suppressed')
utest(ValueError, lambda: type(_failure(RejectInput, private_input, callback_ttor).__context__))

# An input error that a callback raises propagates unchanged and gains path steps.
utest(((0,), 'rejected by the prefigure', RejectInput, str, None), _failure_facts, list[RejectInput], [private_input],
  public_error_ttor)

# An input error from a nested transtruct call inside a callback passes through with its notes and path.
nested_call_ttor = Transtructor(strict=False, sensitive=True)

@dataclass
class Wrapper:
  inner:list[int]

@nested_call_ttor.prefigure(Wrapper)
def _prefigure_wrapper(desired:Any, val:Any, ctx:Any) -> Any:
  return {'inner': ttor.transtruct(list[int], val)}

utest(((0,), 'invalid int', int, str, ValueError), _failure_facts, Wrapper, ['x'], nested_call_ttor)


# A schema error is never reported as an input error, even when the transtructor is built during a conversion.

@dataclass
class Animal:
  name:str

@dataclass
class Unbuildable(Animal):
  tags:defaultdict[str,int|str] # No default factory can be inferred.

late_schema_ttor = Transtructor(strict=False, sensitive=True)

@late_schema_ttor.selector(Animal)
def _select_unbuildable(T:Any, val:Any, ctx:Any) -> Any:
  return Unbuildable

utest_exc(TranstructorSchemaError, late_schema_ttor.transtruct, Animal, {'name': 'a', 'tags': {}})
utest_exc(TranstructorSchemaError, late_schema_ttor.transtruct, list[Animal], [{'name': 'a', 'tags': {}}])
utest_exc(TranstructorSchemaError, late_schema_ttor.transtruct, dict[str,Animal], {'k': {'name': 'a', 'tags': {}}})
utest_exc(TranstructorSchemaError, ttor.transtruct, list[TypeVar('T')], []) # type: ignore[misc]

def _selector_error_facts(desired:Any, val:Any) -> tuple[Any,...]:
  try: bad_shape_ttor.transtruct(desired, val)
  except TranstructorSelectorError as e: return (e.selector, e.returned_type, e.declared_type)
  raise AssertionError('Expected a selector error.')

utest((_select_bad, str, Circle|Rect), _selector_error_facts, Circle|Rect, {'radius': 1})
utest((_select_bad, str, Circle|Rect), _selector_error_facts, list[Circle|Rect|None], [{'radius': 1}])


# `bool_for_val` is a standalone helper and raises ValueError.
utest(True, bool_for_val, 'yes')
utest_exc(ValueError, bool_for_val, 'maybe')


# The `sensitive` option decides whether errors contain input data. It changes the detail of an error, not its class.
# The transtructors above are all sensitive; `open_ttor` is not.

open_ttor = Transtructor(strict=False, sensitive=False)
sensitive_ttor = open_ttor.derive(sensitive=True)

for _open_desired, _open_val in ((int, private_input), (list[int], [private_input]), (dict[str,int], {private_input: 1.5}),
 (DC1, {'a': private_input, 'b': 'b'}), (RejectInput, private_input)):
  utest_val(True, private_input in _failure_text(_open_desired, _open_val, open_ttor), desc=f'input shown for {_open_desired}')
  utest_val(False, private_input in _failure_text(_open_desired, _open_val, sensitive_ttor),
    desc=f'input withheld for {_open_desired}')
  utest(TranstructorInputError, lambda: type(_failure(_open_desired, _open_val, open_ttor)))

# A non-sensitive transtructor keeps the message of a replaced exception and chains it as the cause.
utest(('constructor raised ValueError', 'negative: -1', ValueError), lambda: (
  (e := _failure(Positive, {'x': -1}, open_ttor)).reason, e.cause_message, type(e.__cause__)))
utest("constructor raised ValueError: negative: -1; expected: <class '__main__.Positive'>; received type: dict",
  lambda: str(_failure(Positive, {'x': -1}, open_ttor)))
utest(('constructor raised ValueError', None, None), lambda: (
  (e := _failure(Positive, {'x': -1}, sensitive_ttor)).reason, e.cause_message, e.__cause__))

# Secret fields are redacted in input summaries even when the transtructor is not sensitive.
_open_secret_text = _failure_text(SecretContainer, {'secret': 'hidden-token', 'count': 'x'}, open_ttor)
utest_val(False, 'hidden-token' in _open_secret_text, desc='secret field redacted by a non-sensitive transtructor')
utest_val(True, '<redacted>' in _open_secret_text, desc='redaction marker shown')

# A sensitive transtructor called from the callback of another one keeps its policy.
# The outer transtructor summarizes only its own input and cannot reveal what the inner one withheld.
outer_open_ttor = Transtructor(strict=False, sensitive=False)

@outer_open_ttor.prefigure(Wrapper)
def _prefigure_wrapper_sensitive(desired:Any, val:Any, ctx:Any) -> Any:
  return {'inner': sensitive_ttor.transtruct(list[int], [private_input])} # The outer input does not contain this value.

utest_val(False, private_input in _failure_text(Wrapper, {}, outer_open_ttor),
  desc='inner sensitive failure is not revealed by an outer transtructor')
utest(((0,), None, None), lambda: ((e := _failure(Wrapper, {}, outer_open_ttor)).path, e.cause_message, e.__cause__))

# The reverse case: a non-sensitive transtructor called from the callback of a sensitive one also keeps its policy.
# The cause that the inner transtructor chained stays, and the outer one adds no input summary.
outer_sensitive_ttor = Transtructor(strict=False, sensitive=True)

@outer_sensitive_ttor.prefigure(Wrapper)
def _prefigure_wrapper_open(desired:Any, val:Any, ctx:Any) -> Any:
  return {'inner': open_ttor.transtruct(list[int], ['x'])}

utest(((0,), "invalid literal for int() with base 10: 'x'", ValueError), lambda: (
  (e := _failure(Wrapper, [private_input], outer_sensitive_ttor)).path, e.cause_message, type(e.__cause__)))
utest_val(False, private_input in _failure_text(Wrapper, [private_input], outer_sensitive_ttor),
  desc='outer sensitive input is not summarized around an inner non-sensitive failure')


# Every site that replaces a foreign exception applies the policy of its transtructor.

def _sensitive_replacement_facts(desired:Any, val:Any, transtructor:Transtructor) -> tuple[Any,...]:
  e = _failure(desired, val, transtructor)
  return (e.reason, e.cause_type, e.cause_message, e.__cause__, e.__suppress_context__)


def _open_replacement_facts(desired:Any, val:Any, transtructor:Transtructor) -> tuple[Any,...]:
  e = _failure(desired, val, transtructor)
  return (e.reason, e.cause_type, type(e.__cause__), e.cause_message == str(e.__cause__))


class NotIterable: pass


_replacement_cases:tuple[tuple[str,type[Exception],Any,Any,Transtructor],...] = (
  ('constructor raised ValueError', ValueError, Positive, {'x': -1}, ttor),
  ('constructor raised TypeError', TypeError, NTU1, {'x': 1}, ttor),
  ('invalid int', ValueError, int, 'x', ttor),
  ('invalid float', ValueError, float, 'x', ttor),
  ('invalid bool', KeyError, bool, 'maybe', ttor),
  ('invalid bool', TypeError, bool, [], ttor),
  ('invalid date', ValueError, date, 'x', ttor),
  ('invalid datetime', ValueError, datetime, 'x', ttor),
  ('invalid time', ValueError, time, 'x', ttor),
  ('input is not iterable', TypeError, Positive, NotIterable(), ttor),
  ('expected a key-value pair at entry 0', TypeError, dict[str,int], [1], ttor),
  ('expected a key-value pair at entry 0', ValueError, dict, [(1, 2, 3)], ttor),
  ('conversion raised TypeError', TypeError, dict[object,int], [([], 1)], ttor),
  ('conversion raised TypeError', TypeError, dict, [([], 1)], ttor),
  ('conversion raised ValueError', ValueError, RejectInput, private_input, callback_ttor),
  ('conversion raised ValueError', ValueError, RejectInput, private_input, selector_ttor),
)

for _reason, _cause_type, _rep_desired, _rep_val, _rep_ttor in _replacement_cases:
  utest((_reason, _cause_type, None, None, True), _sensitive_replacement_facts, _rep_desired, _rep_val, _rep_ttor,
    _utest_label=f'sensitive replacement: {_reason}; {_rep_desired}')
  utest((_reason, _cause_type, _cause_type, True), _open_replacement_facts, _rep_desired, _rep_val,
    _rep_ttor.derive(sensitive=False), _utest_label=f'open replacement: {_reason}; {_rep_desired}')


# A transtructor error raised inside a constructor or a scalar parser is not replaced.

class CallsTranstructor:
  def __init__(self, val:Any) -> None:
    self.val = ttor.transtruct(list[int], val)

class RaisesSchemaError:
  def __init__(self, val:Any) -> None: raise TranstructorSchemaError('from a constructor')

class IntRaisesSchemaError:
  def __int__(self) -> int: raise TranstructorSchemaError('from __int__')

utest(((0,), 'invalid int', int, str, ValueError), _failure_facts, CallsTranstructor, [['x']])
utest_exc(TranstructorSchemaError('from a constructor'), ttor.transtruct, RaisesSchemaError, 1)
utest_exc(TranstructorSchemaError('from __int__'), ttor.transtruct, int, IntRaisesSchemaError())


# The structure of the replacement sites is checked statically, so that a site added later cannot break the rules.

def _replacement_site_violations(source:str) -> tuple[int,list[str]]:
  '''
  Check the rules of `Transtructor._raise_replacement` in module source text.
  Return the number of calls to it and a description of each violation.
  * It is called only from an `except` clause.
  * If that clause can catch a transtructor error, the preceding clauses of the same `try` statement catch both classes.
  * A TranstructorInputError raised directly in an `except` clause is raised `from None`,
    because implicit chaining would otherwise show the handled exception in tracebacks.
  '''
  namespace = {**vars(builtins), **vars(pithy.transtruct)}
  error_classes = (TranstructorInputError, TranstructorSchemaError)

  def caught_classes(handler:ast.ExceptHandler) -> tuple[type,...]:
    if handler.type is None: return (BaseException,)
    val = eval(compile(ast.Expression(handler.type), '<handler>', 'eval'), namespace)
    return val if isinstance(val, tuple) else (val,)

  def catches(classes:tuple[type,...], error_class:type) -> bool:
    return issubclass(error_class, classes)

  count = 0
  violations:list[str] = []

  def visit(node:ast.AST, try_node:ast.Try|None, handler:ast.ExceptHandler|None) -> None:
    nonlocal count
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)): try_node = handler = None
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == '_raise_replacement':
      count += 1
      if try_node is None or handler is None:
        violations.append(f'line {node.lineno}: _raise_replacement is called outside an except clause.')
      else:
        classes = caught_classes(handler)
        preceding = tuple(c for h in try_node.handlers[:try_node.handlers.index(handler)] for c in caught_classes(h))
        for error_class in error_classes:
          if catches(classes, error_class) and not catches(preceding, error_class):
            violations.append(f'line {node.lineno}: the clause can pass {error_class.__name__} to _raise_replacement.')
    if isinstance(node, ast.Raise) and handler is not None and isinstance(node.exc, ast.Call) \
     and isinstance(node.exc.func, ast.Name) and node.exc.func.id == 'TranstructorInputError' \
     and not (isinstance(node.cause, ast.Constant) and node.cause.value is None):
      violations.append(f'line {node.lineno}: TranstructorInputError is raised in an except clause without `from None`.')
    if isinstance(node, ast.Try):
      for stmt in (*node.body, *node.orelse, *node.finalbody): visit(stmt, try_node, handler)
      for h in node.handlers:
        for stmt in h.body: visit(stmt, node, h)
      return
    for child in ast.iter_child_nodes(node): visit(child, try_node, handler)

  visit(ast.parse(source), None, None)
  return count, violations


def _violation_count(source:str) -> int: return len(_replacement_site_violations(source)[1])

with open(pithy.transtruct.__file__) as _f: _transtruct_source = _f.read()
utest([], lambda: _replacement_site_violations(_transtruct_source)[1])
utest(True, lambda: _replacement_site_violations(_transtruct_source)[0] >= 5, _utest_label='the static check finds the sites')

# The check itself detects each kind of violation.
utest(0, _violation_count, '''
try: f()
except _transtructor_errors: raise
except Exception as e: self._raise_replacement(e, 'r', T, v)
''')
utest(0, _violation_count, '''
try: f()
except TranstructorSchemaError: raise
except TranstructorInputError as e: raise
except Exception as e: self._raise_replacement(e, 'r', T, v)
''')
utest(0, _violation_count, '''
try: f()
except (TypeError, ValueError) as e: self._raise_replacement(e, 'r', T, v)
''')
utest(2, _violation_count, '''
try: f()
except Exception as e: self._raise_replacement(e, 'r', T, v)
''')
utest(1, _violation_count, '''
try: f()
except TranstructorInputError: raise
except Exception as e: self._raise_replacement(e, 'r', T, v)
''')
utest(1, _violation_count, 'self._raise_replacement(e, "r", T, v)')
utest(1, _violation_count, '''
try: f()
except KeyError: raise TranstructorInputError('r', T, v)
''')
utest(0, _violation_count, '''
try: f()
except KeyError: raise TranstructorInputError('r', T, v) from None
''')


# A selector cannot be registered for `object` or `Any`; values of those types pass through unchanged.

type AnyAlias = Any

for _unselectable in (object, Any, AnyAlias, Annotated[object, 'meta']):
  utest_exc(TypeError, Transtructor(strict=False, sensitive=True).selector, _unselectable)


# Registration normalizes the type form, so an alias or Annotated wrapper registers its underlying form.

@dataclass
class DC1Sub(DC1): pass

@dataclass
class AliasOther:
  c:int

type DC1Alias = DC1
type DC1Union = DC1|AliasOther

alias_selector_ttor = Transtructor(strict=False, sensitive=True)

@alias_selector_ttor.selector(DC1Union)
def _select_for_union_alias(T:Any, val:Any, ctx:Any) -> Any:
  return DC1 if 'a' in val else AliasOther

utest(AliasOther(2), alias_selector_ttor.transtruct, DC1|AliasOther, {'c': 2})
utest(DC1(1, 'a'), alias_selector_ttor.transtruct, DC1Union, {'a': 1, 'b': 'a'})

class_alias_ttor = Transtructor(strict=False, sensitive=True)

@class_alias_ttor.selector(DC1Alias)
def _select_for_class_alias(T:Any, val:Any, ctx:Any) -> Any:
  return DC1Sub

@class_alias_ttor.prefigure(Annotated[AliasOther, 'meta'])
def _prefigure_for_annotated(T:Any, val:Any, ctx:Any) -> Any:
  return {'c': val}

utest(DC1Sub(1, 'a'), class_alias_ttor.transtruct, DC1, {'a': 1, 'b': 'a'})
utest(AliasOther(3), class_alias_ttor.transtruct, AliasOther, 3)
utest_exc(TypeError, class_alias_ttor.prefigure, AnyAlias) # An alias of a primitive is still rejected.


# An input error is not chained to an AttributeError from probing the input for `items`.
# Such a context would be rendered in tracebacks, and an input class can quote its own content in the message.

class QuotesContent:
  def __init__(self, content:str) -> None: self.content = content
  def __getattr__(self, name:str) -> Any: raise AttributeError(f'no {name} on {self.content}')
  def __iter__(self) -> Any: return iter([1])

utest_val(None, _failure(dict[str,int], 'ab').__context__, desc='atom input for a dict type has no context')
utest_val(None, _failure(Counter[str], QuotesContent(private_input)).__context__, desc='Counter element failure has no context')
utest_val(False, private_input in _failure_text(Counter[str], QuotesContent(private_input)),
  desc='input attribute error is not rendered for a Counter element failure')
utest_val(False, private_input in _failure_text(dict[str,int], QuotesContent(private_input)),
  desc='input attribute error is not rendered for a pair failure')


# A sensitive transtructor does not render the implicit context of an input error; any other transtructor does.
# The context arises when a callback raises an input error inside its own `except` clause without `from`.

implicit_context_ttor = Transtructor(strict=False, sensitive=True)

@implicit_context_ttor.prefigure(RejectInput)
def _prefigure_raises_in_handler(desired:Any, val:Any, ctx:Any) -> Any:
  try: raise KeyError(val)
  except KeyError: raise TranstructorInputError('rejected in a handler', desired, val)

utest((KeyError, True), lambda: (
  type((e := _failure(RejectInput, private_input, implicit_context_ttor)).__context__), e.__suppress_context__))
utest_val(False, private_input in _failure_text(list[RejectInput], [private_input], implicit_context_ttor),
  desc='implicit context is not rendered by a sensitive transtructor')
utest_val(True, private_input in _failure_text(list[RejectInput], [private_input], implicit_context_ttor.derive(sensitive=False)),
  desc='implicit context is rendered by a non-sensitive transtructor')

# The same holds when a callback calls a transtructor inside its own `except` clause.
@implicit_context_ttor.prefigure(Wrapper)
def _prefigure_converts_in_handler(desired:Any, val:Any, ctx:Any) -> Any:
  try: raise KeyError(private_input)
  except KeyError: return {'inner': ttor.transtruct(list[str], [1])}

utest_val(False, private_input in _failure_text(Wrapper, {}, implicit_context_ttor),
  desc='implicit context of a nested conversion is not rendered by a sensitive transtructor')


# Errors can be copied and pickled. Pickling replaces attributes that cannot be pickled with placeholders.

def _local_class() -> type:
  class Local: pass
  return Local

def _error_state(e:Exception) -> tuple[Any,...]:
  return (type(e), str(e), getattr(e, '__notes__', None), tuple(sorted(e.__dict__.items(), key=lambda p: p[0])))

def _pickled[E:Exception](e:E) -> E:
  loaded:E = pickle_loads(pickle_dumps(e))
  return loaded

_pickle_failure = _failure(dict[str,list[int]], {'a': [0, 'x']})
utest(_error_state(_pickle_failure), lambda: _error_state(copy(_pickle_failure)))
utest(_error_state(_pickle_failure), lambda: _error_state(_pickled(_pickle_failure)))
utest(_pickle_failure.path, lambda: _pickled(_pickle_failure).path)

_local_type:Any = _local_class()
_local_failure = TranstructorInputError('rejected', list[_local_type], _local_type(), cause_type=_local_type)
utest(_error_state(_local_failure), lambda: _error_state(copy(_local_failure))) # Copying keeps the unpicklable attributes.
utest((str(_local_failure), UnpicklableType, UnpicklableType, UnpicklableType), lambda: (
  str(e := _pickled(_local_failure)), e.desired_type, e.received_type, e.cause_type))

_selector_error = TranstructorSelectorError(_select_bad, int, str)
utest(_error_state(_selector_error), lambda: _error_state(copy(_selector_error)))
_local_selector_error = TranstructorSelectorError(lambda T, val, ctx: T, _local_class(), str)
utest(_error_state(_local_selector_error), lambda: _error_state(copy(_local_selector_error)))
utest((str(_local_selector_error), None, UnpicklableType, str), lambda: (
  str(e := _pickled(_local_selector_error)), e.selector, e.returned_type, e.declared_type))
_builtin_selector_error = TranstructorSelectorError(len, int, str) # type: ignore[arg-type] # Any function that pickles will do.
utest((str(_builtin_selector_error), len, int, str), lambda: (
  str(e := _pickled(_builtin_selector_error)), e.selector, e.returned_type, e.declared_type))


# Recursive types: a class can refer to itself directly, through a union or a collection, and through other classes.

@dataclass
class RecNode:
  name:str
  children:list[RecNode]
  parent:RecNode|None = None
  by_name:dict[str,RecNode]|None = None
  pair:tuple[RecNode,int]|None = None

rec_ttor = Transtructor(strict=True, sensitive=True)

utest(RecNode('a', [RecNode('b', [], parent=RecNode('c', [])), RecNode('d', [], by_name={'e': RecNode('e', [])})],
    pair=(RecNode('f', []), 1)),
  rec_ttor.transtruct, RecNode, {'name': 'a', 'pair': [{'name': 'f', 'children': []}, '1'], 'children': [
    {'name': 'b', 'children': [], 'parent': {'name': 'c', 'children': []}},
    {'name': 'd', 'children': [], 'by_name': {'e': ['e', []]}}]})

# The recursion can be entered through a type that the class refers to.
utest([RecNode('a', [RecNode('b', [])])], Transtructor(strict=True, sensitive=True).transtruct, list[RecNode], [['a', [['b', []]]]])

# A failure in a nested level is reported with the whole path.
utest(('children', 0, 'children', 1, 'name'), lambda: _failure(RecNode, {'name': 'a', 'children': [
  {'name': 'b', 'children': [{'name': 'c', 'children': []}, {'name': 0, 'children': []}]}]}, rec_ttor).path)

# Mutual recursion between two classes.

@dataclass
class RecDir:
  entries:list[RecEntry]

@dataclass
class RecEntry:
  name:str
  dir:RecDir|None = None

utest(RecDir([RecEntry('a'), RecEntry('b', RecDir([RecEntry('c')]))]), rec_ttor.transtruct, RecDir,
  {'entries': [{'name': 'a'}, {'name': 'b', 'dir': {'entries': [{'name': 'c'}]}}]})

# A recursive type alias.
type RecTree = list[RecTree]
type RecJson = dict[str,RecJson]|list[RecJson]|str|int|None

utest([[], [[]]], rec_ttor.transtruct, RecTree, ([], ([],)))
utest_exc(TranstructorInputError, rec_ttor.transtruct, RecTree, [[], [[0]]])
utest_exc(TranstructorInputError, Transtructor(strict=True, sensitive=False).transtruct, RecTree, [[], [[0]]])
#^ A non-sensitive transtructor searches the recursive alias for redacted types in order to summarize the input.

rec_json_ttor = Transtructor(strict=True, sensitive=True)

@rec_json_ttor.selector(dict[str,RecJson]|list[RecJson])
def _select_rec_json(T:Any, val:Any, ctx:Any) -> Any:
  return dict[str,RecJson] if isinstance(val, dict) else list[RecJson]

utest({'a': [1, 'b', None, {'c': []}]}, rec_json_ttor.transtruct, RecJson, {'a': (1, 'b', None, {'c': ()})})

# Input nested more deeply than the interpreter recursion limit allows is an input error.
def _deep_tree(depth:int) -> list[Any]:
  tree:list[Any] = []
  for _ in range(depth): tree = [tree]
  return tree

utest(RecursionError, lambda: _failure(RecTree, _deep_tree(100_000), rec_ttor).cause_type)

# A schema error in a recursive type leaves no transtructor functions in the cache.
# `RecBadPart` refers back to `RecBad`, so its function is complete before the build of `RecBad` fails.

@dataclass
class RecBad:
  part:RecBadPart
  unsupported:defaultdict[str,int|str]

@dataclass
class RecBadPart:
  whole:RecBad|None = None

rec_bad_ttor = Transtructor(strict=True, sensitive=True)
utest_exc(TranstructorSchemaError, rec_bad_ttor.transtructor_for, RecBad)
utest_exc(TranstructorSchemaError, rec_bad_ttor.transtructor_for, RecBadPart)
utest_exc(TranstructorSchemaError, rec_bad_ttor.transtructor_for, RecBad)
utest(RecNode('a', []), rec_bad_ttor.transtruct, RecNode, ['a', []]) # The transtructor remains usable for other types.
