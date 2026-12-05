# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.


from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import asdict as dataclass_asdict
from datetime import date, datetime, time
from functools import cache, reduce
from inspect import Parameter, signature
from itertools import zip_longest
from operator import or_
from os import environ
from pickle import dumps as pickle_dumps
from threading import RLock
from types import MethodType, NoneType
from typing import (Any, cast, ClassVar, get_args, get_origin, get_type_hints, Literal, NamedTuple, NoReturn, TypeAliasType,
  TypeForm, TypeVar, Union)

from .secrets import SecretBytes, SecretStr
from .type_utils import is_a, is_dataclass_instance, is_namedtuple, is_type_namedtuple, normalize_type_form


_context_keywords_ = ['Annotated', 'Literal', 'TypeForm', 'blank values', 'coercion', 'csv', 'dataclasses', 'deserialization',
  'json', 'namedtuple', 'polymorphic types', 'recursive conversion', 'type conversion', 'type hints', 'typed data',
  'union types']


Desired = TypeVar('Desired')
Ctx = Any
Input = Any

type SelectorFn = Callable[[TypeForm[Any],Input,Ctx],TypeForm[Any]] # Takes the desired type form (a class or union form), raw input, and context; returns the output type form to construct.
type PrefigureFn = Callable[[TypeForm[Any],Input,Ctx],Input] # Takes the desired type form, raw input, and context; returns input reshaped for transtruction.
type TranstructFn[Desired] = Callable[[Input,Ctx],Desired] # Takes raw input and context; returns transtructed output of the desired type.
type ScalarMethod = Callable[[Transtructor,Input,Ctx],Any] # An unbound Transtructor method that converts to a primitive or scalar type.


def _cache[**P, R](fn:Callable[P,R]) -> Callable[P,R]:
  'Typed wrapper for functools.cache, which erases the wrapped signature (Hashable args, unbound return TypeVars).'
  return cache(fn) # type: ignore[return-value] # The _lru_cache_wrapper type does not parameterize over the wrapped signature.


class EntryKey(NamedTuple):
  'A path step: the key of the mapping entry at `idx`, counted in iteration order.'
  idx:int


class EntryVal(NamedTuple):
  'A path step: the value of the mapping entry at `idx`, counted in iteration order.'
  idx:int


type PathStep = str|int|EntryKey|EntryVal
'''
One step from a container to the part that failed.
A str is a declared field name and an int is an element index.
A mapping entry is identified by its index and not by its key, because keys are input data.
'''



class TranstructorInputError(Exception):
  '''
  The input cannot be converted to the desired type.
  This is the only exception class that conversion raises for unacceptable input, so it is the one that callers should catch.

  A failure deep in the input is raised once, where it occurs. Each enclosing level then adds a note and a path step
  to that same exception, so the notes read from the failure outward.

  The transtructor decides how much the error reveals; see the `sensitive` option of Transtructor.
  For a sensitive transtructor the message and notes describe declared types, declared fields and positions,
  and contain no input data, so they can be logged and shown.
  Otherwise the notes also summarize the input at each level.

  An exception raised by a callback (a constructor, prefigure or selector) or a parser is replaced by this class.
  Its class is kept as `cause_type` and named in `reason`.
  Its message may contain input data, so a sensitive transtructor raises the replacement `from None`.
  Traceback rendering then omits the original exception, but it remains reachable as `__context__`.
  Any other transtructor keeps the message as `cause_message` and chains the original as the cause.

  A prefigure or selector may raise this class itself to reject input with a reason of its own.
  Such an error is not replaced: it propagates and gains notes like any other.
  Its reason is shown by every transtructor, so it must not contain data that the source treats as sensitive.
  The same holds for a cause that the callback chains with `from`.
  An exception that the callback was handling when it raised is chained implicitly; a sensitive transtructor
  keeps tracebacks from rendering it, and any other transtructor shows it.

  The error can be copied and pickled. Pickling keeps the message, notes and path.
  It replaces a `desired_type`, `received_type` or `cause_type` that cannot be pickled with UnpicklableType.
  '''

  reason:str
  'The short description of the failure, without the expected and received types.'

  desired_type:TypeForm[Any]
  'The desired type at the point of failure.'

  received_type:type
  'The class of the input at the point of failure.'

  cause_type:type[BaseException]|None
  'The class of the callback or parser exception that this error replaced, or None if there was none.'

  cause_message:str|None
  'The message of the exception that this error replaced. None for a sensitive transtructor, and when there was none.'

  def __init__(self, reason:str, desired_type:TypeForm[Any], val:Any, *, cause_type:type[BaseException]|None=None,
   cause_message:str|None=None) -> None:
    self.reason = reason
    self.desired_type = desired_type
    self.received_type = type(val)
    self.cause_type = cause_type
    self.cause_message = cause_message
    self._steps:list[PathStep] = [] # Innermost first, in the order that the enclosing levels add them.
    cause = f': {cause_message}' if cause_message else ''
    super().__init__(f'{reason}{cause}; expected: {desired_type}; received type: {self.received_type.__qualname__}')


  def __copy__(self) -> TranstructorInputError: return _copy_error(self)


  def __reduce__(self) -> tuple[Any,...]:
    return _reduce_error(self, desired_type=UnpicklableType, received_type=UnpicklableType, cause_type=UnpicklableType)


  @property
  def path(self) -> tuple[PathStep,...]:
    '''
    The steps from the outermost desired type to the part of the input that failed.
    For example, `('items', 2, 'count')` is field `count` of element 2 of field `items`.
    '''
    return tuple(reversed(self._steps))


  def _add_step(self, step:PathStep, desc:str, container_type:TypeForm[Any], detail:str='') -> None:
    'Record that the failure lies within the part of `container_type` that `step` identifies, as a path step and a note.'
    self._steps.append(step)
    self.add_note(f'note: {desc} of {container_type}{detail}')



class TranstructorSchemaError(Exception):
  '''
  The desired type cannot be transtructed as declared. This is a programming error, not an input error.
  Examples are an unsupported type form and a union that requires a selector but has none registered.

  Transtructors are built on first use, so this can be raised by the first conversion to a type, including a nested one.
  It is deliberately not a TranstructorInputError: a caller that reports input errors to a client must not report this one.
  It is not a TypeError either, so that a handler for the TypeError of some other operation cannot catch it by accident.
  The message contains only types and function names.
  '''



class TranstructorSelectorError(TranstructorSchemaError):
  '''
  A selector returned a type that does not refine the type that it was asked to select for.
  Unlike other schema errors this is detected per input value, so it may occur for only some inputs.

  The error can be copied and pickled. Pickling keeps the message.
  It replaces a `selector` that cannot be pickled with None, and such a type with UnpicklableType.
  '''

  selector:SelectorFn|None
  'The selector that returned the type. None if the error was pickled and the selector could not be.'

  returned_type:TypeForm[Any]
  'The type that the selector returned.'

  declared_type:TypeForm[Any]
  'The type that the selector was asked to select for.'

  def __init__(self, selector:SelectorFn, returned_type:TypeForm[Any], declared_type:TypeForm[Any]) -> None:
    self.selector = selector
    self.returned_type = returned_type
    self.declared_type = declared_type
    name = getattr(selector, '__qualname__', type(selector).__qualname__)
    super().__init__(f'selector {name} returned {returned_type}, which does not refine the declared type {declared_type}.')


  def __copy__(self) -> TranstructorSelectorError: return _copy_error(self)


  def __reduce__(self) -> tuple[Any,...]:
    return _reduce_error(self, selector=None, returned_type=UnpicklableType, declared_type=UnpicklableType)



class UnpicklableType(Exception):
  '''
  The placeholder for a type that could not be pickled as an attribute of a transtructor error.
  Classes and functions are pickled by module and qualified name, so one defined inside a function cannot be pickled.
  The error message still names the original type.

  This is an exception class so that it is a valid `cause_type`. It is never raised.
  '''



class Transtructor:
  '''
  A transtructor is an object that facilitates transforming typed data.
  It is typically used to convert parsed but softly typed data (e.g. CSV or JSON) into well-typed data.
  However it can also be used to convert between different types of strongly typed data,
  for example namedtuples from parse trees or dataclasses from other sources.

  Transtructor attempts to provide automatic conversions of many structural types while not being too magicial.

  The `strict` flag controls handling of unrecognized keys in mapping input for struct-like desired types.
  Strict transtructors raise TranstructorInputError; lax ones ignore them.

  Conversion of unacceptable input raises TranstructorInputError and no other class; see its docstring for the details.
  A desired type that cannot be transtructed as declared raises TranstructorSchemaError.
  Do not catch it together with input errors, because it indicates a programming error.

  The required `sensitive` option declares whether the source may carry data that must not appear in errors and logs.
  It changes the detail of an error but never its class.
  A sensitive transtructor describes declared types, declared fields and entry indices without formatting input values or keys,
  and it suppresses the messages and chains of exceptions raised by callbacks.
  Any other transtructor summarizes the input in the notes of an error and keeps those messages and chains.
  Summaries redact SecretStr and SecretBytes fields in both cases. That alone does not protect a sensitive source,
  because malformed input can place a secret under a field of another type, and exception messages can quote any value.
  Debuggers and traceback tools that capture locals can also expose input data.

  Set PITHY_DBG_TRANSTRUCT=1 before importing this module to make every sensitive transtructor show the same detail
  as the others, for development. The flag is read once at module load.

  A Transtructor instance is first (optionally) configured in order to customize the transformation.
  It is then invoked using `transtructor_for` or `transtruct`.

  `transtructor_for` takes a desired type and returns a transtructor function.
  A transtructor function takes a generic value, e.g. a JSON value or a CSV row, and returns a well typed value.

  `transtruct` simply calls `transtructor_for` and then invokes the transtructor function on the provided value.

  A transtructor instance is the conversion strategy for one kind of source, such as a CSV dialect or an API response format.
  Its options, selectors and prefigures together describe that source. Use `derive` to obtain a transtructor
  for a related source that shares the selectors and prefigures but differs in its options.

  The `blank_to_none` flag declares how the source represents an absent value.
  It defaults to False, which is correct for typed sources (e.g. JSON, database rows, Python objects),
  where the empty string and None are distinct values.
  Pass True for string-only sources (e.g. CSV, form data, INI, environment variables), which cannot represent None directly.
  The empty string then transtructs to None for every desired union type that has a None member, at any depth,
  unless another member accepts the empty string as it is.
  A value that is already a member of the desired union thus passes through unchanged:
  `str|None` receives the empty string as `''`, while `datetime|None` and `int|None` receive None.
  Only the empty string is treated as blank; handle dataset-specific sentinels such as 'NA' with a prefigure.

  String and bytes-like input (see `atom_types`) is never iterated to produce the elements of a desired collection type.
  For example `'ab'` is rejected for `list[str]` instead of converting to `['a', 'b']`.
  For a struct-like desired type, such an input is treated as a single positional argument.
  Register a prefigure for the desired collection type to split or decode such input explicitly.

  Mapping input is likewise rejected for a desired collection type that is not itself a mapping,
  because iterating a mapping yields only its keys and silently discards the values.
  Pass the `keys()`, `values()` or `items()` view of the mapping to convert that view.

  A desired standard collection class (see `standard_collection_types`) always produces an instance of exactly that class.
  The input is rebuilt from its elements even when it is an instance of a subclass, so e.g. an OrderedDict input
  for `dict[str,int]` produces a dict. A desired standard scalar type (see `standard_scalar_types`) likewise produces
  exactly that class, but an input that is an instance of a strict subclass of a standard scalar type is rejected,
  because converting it could call overridden methods.
  Any other desired class is a domain type, whose subclasses express polymorphism:
  an instance of the class or of a subclass passes through unchanged, which aliases the input.

  A desired `deque[T]` is constructed unbounded, because the type cannot express `maxlen`.
  Apply the bound in the owning class, for example in `__post_init__`.

  A desired `defaultdict[K,V]` takes the class of `V` as its default factory, so `defaultdict[str,list[str]]`
  constructs `defaultdict(list)`. A union value type with a None member, such as `int|None`, defaults to None.
  The default factory of a defaultdict input is ignored.
  A value type with no zero-argument class to call, such as `int|str`, is rejected when the transtructor is built.
  See `_default_factory_for` for the exact rules.

  Use @transtructor.selector and @transtructor.prefigure to register custom helper functions on a transtructor instance.
  Both dispatch on the desired (output) type, not on the runtime type of the input value.
  Registration is keyed by a type, and lookup walks that desired type's MRO, so a function registered on a base class
  also applies when constructing its subclasses.

  Selectors are functions that choose the concrete output type from the raw input value.
  These are necessary for polymorphic cases such as union types and class families,
  where desired type is polymorphic and the transtructor has to decide which subtype to choose for each input datum.
  The declared type alone does not determine what to construct, so the selector inspects the input to decide.
  A selector receives the current desired type, the raw input, and the context, and returns the type to construct.
  Selection iterates: the returned subtype is itself looked up for a selector, allowing progressive refinement,
  until a selector returns the type it was passed or no further selector is registered.

  A selector cannot be registered for `object` or `Any`. Values of those desired types always pass through unchanged.

  A selector may be registered for union forms, which have no MRO and are matched exactly.
  Unions are order-insensitive so `Circle|Rect` and `Rect|Circle` are the same key.
  Unions with more than one non-primitive member require such a selector.
  Values of exactly a primitive member class pass through,
  and all other values are dispatched to the member chosen by the selector.
  The lookup key is the union of just the non-primitive members,
  so a selector registered for `Circle|Rect` also serves `Circle|Rect|None` and `Circle|Rect|str`.

  Prefigures are functions that reshape the raw input value before the desired type is constructed.
  A prefigure receives the desired type, the raw input, and the context, and returns the altered input.
  Whether or not the alteration is a mutation of the original input value is up to the programmer to decide.
  Mutating original values can be faster, but care must be taken to avoid aliasing problems.
  For example, mutating a list/dict from a JSON tree is safe so long as the JSON library does not reuse
  substructure, and the transtructor is the only consumer of the tree.

  A desired type may be recursive: a class can refer to itself in its fields, directly or through other types.
  Examples are `children:list[Node]` and `parent:Node|None`. A `type X = ...` alias can also refer to itself.
  Conversion recurses once per level of nesting in the input, and each level uses several Python stack frames.
  Input nested more deeply than the interpreter recursion limit allows is rejected with a TranstructorInputError.
  '''

  def __init__(self, *, strict:bool, sensitive:bool, blank_to_none:bool=False) -> None:
    self.strict = strict
    self.sensitive = sensitive
    self.blank_to_none = blank_to_none
    self.shows_input = dbg_transtruct or not sensitive # Whether errors may contain input data; see the class docstring.
    self._selectors:dict[TypeForm[Any],SelectorFn] = {}
    self._prefigures:dict[TypeForm[Any],PrefigureFn] = {}
    #^ The registration tables are private: the `selector` and `prefigure` decorators normalize and validate each key.
    self._transtructors = _BuildCache() # The results of `transtructor_for`.
    self._post_selector_transtructors = _BuildCache() # The results of `transtructor_post_selector_for`.
    self._forward_cells:dict[TypeForm[Any],list[TranstructFn[Any]]] = {}
    #^ One cell for each type that `transtructor_for` is currently building. See `_forward_transtructor`.
    self._build_depth = 0 # The number of nested builds in progress. See `_build`.
    self._build_lock = RLock() # Guards the build state above, except for lookups of finished results.


  def derive(self, *, strict:bool|None=None, sensitive:bool|None=None, blank_to_none:bool|None=None) -> Transtructor:
    '''
    Return a new transtructor that shares the selectors and prefigures of this one.
    Each option that is given replaces the option of this transtructor; the others are kept.

    The registration tables are shared, not copied, so a selector or prefigure registered through either transtructor
    applies to both. As for any transtructor, register everything before the first conversion.
    '''
    derived = Transtructor(strict=(self.strict if strict is None else strict),
      sensitive=(self.sensitive if sensitive is None else sensitive),
      blank_to_none=(self.blank_to_none if blank_to_none is None else blank_to_none))
    derived._selectors = self._selectors
    derived._prefigures = self._prefigures
    return derived


  def transtruct(self, desired_type:TypeForm[Desired], val:Input, *, ctx:Ctx|None=None, dbg:bool=False) -> Desired:
    try:
      transtructor = self.transtructor_for(desired_type)
    except (TypeError, TranstructorSchemaError) as e:
      # The hint is for swapped arguments. A valid type form can also fail here, because it or a nested type is unsupported.
      if not _is_type_form_like(desired_type):
        detail = 'transtruct argument 1 should be the desired type.'
        if self.shows_input: detail += f' Received: {_limited_repr(desired_type, Any)}'
        e.add_note(detail)
      raise
    if dbg: print(f'transtructor for type:{desired_type!r}: {transtructor!r}')
    return transtructor(val, ctx)


  def transtructor_for(self, desired_type:TypeForm[Desired]) -> TranstructFn[Desired]:
    '''
    Return a "transtructor" function for the desired output type.
    A transtructor function takes a single argument value and returns a transformed value of the desired output type.
    The desired type is a TypeForm (PEP 747): in addition to regular and generic types it accepts Literal types,
    None as shorthand for NoneType, and `type X = ...` aliases and Annotated wrappers thereof.

    This method is cached per Transtructor instance because the results should be deterministic per type.
    This means that the transtructor instance must not be further customized after the first call to this method.

    The function for a type is built together with the functions for all of the types that it refers to.
    The exceptions are the types that a selector chooses, which are built when the selector first returns them.
    A schema error in any type that is built leaves none of the functions of that build in the cache.
    '''
    try: return self._transtructors.done[desired_type]
    except KeyError: pass

    with self._build_lock:
      normalized_type = normalize_type_form(desired_type)
      cache = self._transtructors
      transtructor = cache.get(normalized_type)
      if transtructor is None:
        if (cell := self._forward_cells.get(normalized_type)) is not None:
          return _forward_transtructor(cell)
          #^ This type is being built by an enclosing call, so the desired type is recursive.
        self._forward_cells[normalized_type] = cell = []
        try: transtructor = self._build(cache, normalized_type, self._transtructor_for_normalized)
        finally: del self._forward_cells[normalized_type]
        cell.append(transtructor)
      if normalized_type is not desired_type and normalized_type in cache.done:
        cache.done[desired_type] = transtructor # Let an alias or Annotated wrapper skip normalization next time.
      return transtructor


  def _transtructor_for_normalized(self, desired_type:TypeForm[Desired]) -> TranstructFn[Desired]:
    if self.selector_fn_for(desired_type):
      return self.try_transtruct(self.transtructor_for_selector(desired_type), desired_type)

    return self.try_transtruct(self.transtructor_post_selector_for(desired_type), desired_type)


  def _build(self, cache:_BuildCache, desired_type:TypeForm[Any], build:Callable[[TypeForm[Any]],TranstructFn[Any]]
   ) -> TranstructFn[Any]:
    '''
    Call `build` for the desired type and record the result in `cache`. The caller must hold the build lock.

    Builds nest, because building the function for a type builds the functions for the types that it refers to.
    The results are held as pending until the outermost build returns, and only then become visible to lookups.
    A pending function can hold a forwarding function for a type whose build is still in progress.
    If that build fails then the forwarding function can never work, so a failure discards every pending result.
    '''
    caches = (self._transtructors, self._post_selector_transtructors)
    self._build_depth += 1
    try: transtructor = build(desired_type)
    except BaseException:
      for c in caches: c.pending.clear()
      raise
    finally: self._build_depth -= 1
    cache.pending[desired_type] = transtructor
    if not self._build_depth:
      for c in caches:
        c.done.update(c.pending)
        c.pending.clear()
    return transtructor


  def try_transtruct[D](self, tf:TranstructFn[D], desired_type:TypeForm[Any]) -> TranstructFn[D]:
    '''
    Wrap a transtruct function so that it raises only TranstructorInputError and TranstructorSchemaError.
    Every transtructor returned by `transtructor_for` is wrapped, so the enclosing levels can rely on that.
    An input error passing through gains a note naming the desired type at this level.
    Any other exception is replaced; examples are a failure of a prefigure, a selector or the iteration of the input.

    A sensitive transtructor also sets `__suppress_context__` on an input error passing through.
    An input error raised without `from` while another exception is being handled is chained to that exception implicitly,
    and its message is not known to be safe to show. This happens when a callback raises an input error, or calls
    a transtructor, inside its own `except` clause. The flag keeps tracebacks from rendering that context.
    It does not affect a cause chained with `from`, and any other transtructor leaves the context visible for debugging.
    '''
    shows_input = self.shows_input

    def _try_transtruct(v:Input, ctx:Ctx) -> D:
      try: return tf(v, ctx)
      except TranstructorSchemaError: raise
      except TranstructorInputError as e: # The usual path of a failure in a nested conversion, or one that a callback raised.
        detail = f'note: desired: {desired_type}; received type: {type(v).__qualname__}'
        if shows_input: detail += f'; input: {_limited_repr(v, desired_type)}'
        else: e.__suppress_context__ = True # See the docstring.
        e.add_note(detail)
        raise
      except Exception as e: self._raise_replacement(e, f'conversion raised {type(e).__qualname__}', desired_type, v)

    return _try_transtruct


  def transtructor_for_selector(self, static_type:TypeForm[Desired]) -> TranstructFn[Desired]:

    def transtruct_with_selector(val:Input, ctx:Ctx) -> Desired:
      type_ = static_type
      #print("transtruct_with_selector static_type:", static_type)
      while selector := self.selector_fn_for(type_):
        #print("  selector:", selector)
        subtype = normalize_type_form(selector(type_, val, ctx))
        #print("  subtype:", subtype)
        if subtype == type_: # Equality rather than identity, because equal type forms need not be identical.
          break
        if not is_type_form_refinement(subtype, type_): raise TranstructorSelectorError(selector, subtype, type_)
        type_ = subtype
      transtructor = self.transtructor_post_selector_for(type_)
      return transtructor(val, ctx)

    return transtruct_with_selector


  def transtructor_post_selector_for(self, desired_type:TypeForm[Desired]) -> TranstructFn[Desired]:
    '''
    Choose a transtructor for the desired output type, but after any selector has been applied.
    This prevents infinite recursion for types whose selectors return the original type,
    which is common for class families.

    This method is cached per Transtructor instance because the results should be deterministic per type.
    It may be called repeatedly at runtime by `transtructor_for_selector`, so the caching is important.

    This means that the transtructor instance must not be further customized after the first call to this method.
    '''
    try: return self._post_selector_transtructors.done[desired_type]
    except KeyError: pass

    with self._build_lock:
      cache = self._post_selector_transtructors
      transtructor = cache.get(desired_type)
      if transtructor is None: transtructor = self._build(cache, desired_type, self._transtructor_post_selector_for)
      return transtructor


  def _transtructor_post_selector_for(self, desired_type:TypeForm[Desired]) -> TranstructFn[Desired]:

    # Primitive types are excluded from prefigure because they are the hottest path
    # and it usually does not make sense to alter their handling across an entire value tree.
    try: return MethodType(primitive_transtructors[desired_type], self)
    except KeyError: pass

    prefigure_fn = self.prefigure_fn_for(desired_type)

    # Other scalar types (e.g. date/datetime/time) can be customized via prefigure.
    try: scalar_fn = MethodType(scalar_transtructors[desired_type], self)
    except KeyError: pass
    else:
      if prefigure_fn:
        def prefigure_and_transtruct_scalar(val:Input, ctx:Ctx) -> Any:
          val = prefigure_fn(desired_type, val, ctx)
          return scalar_fn(val, ctx)
        return prefigure_and_transtruct_scalar
      else:
        return scalar_fn

    origin = get_origin(desired_type)
    type_args = get_args(desired_type)
    if origin and type_args: # Generic types have an origin type and a tuple of type arguments.
      return self.transtructor_for_generic_type(desired_type, prefigure_fn, origin=origin, type_args=type_args)

    # All remaining cases require an actual class; any other form (e.g. a bare TypeVar) is not constructible.
    if not isinstance(desired_type, type):
      raise TranstructorSchemaError(f'transtruction of type form {desired_type!r} is not supported')

    init = getattr(desired_type, '__init__', None)
    if init and init is not object.__init__:
      init_hints = get_type_hints(init)
      init_hints.pop('return', None)
      if init_hints:
        return self.transtructor_for_annotated_class(desired_type, prefigure_fn, init_hints)

    if annotations := get_type_hints(desired_type): # Note: annotated NamedTuple will return hints.
      return self.transtructor_for_annotated_class(desired_type, prefigure_fn, annotations)

    if is_type_namedtuple(desired_type):
      return self.transtructor_for_unannotated_namedtuple(desired_type, prefigure_fn)

    return self.transtructor_for_unannotated_type(desired_type, prefigure_fn)


  def transtructor_for_unannotated_type(self, class_:type[Desired], prefigure_fn:PrefigureFn|None
   ) -> TranstructFn[Desired]:

      rejects_atoms = issubclass(class_, _collection_bases) # A bare collection class would otherwise iterate the atom.
      rejects_mappings = rejects_atoms and not issubclass(class_, (dict, frozendict))
      checks_pairs = class_ in (dict, frozendict)
      #^ Exact classes only, because a subclass constructor can give its iterable argument another meaning, as Counter does.
      is_standard = class_ in standard_collection_types

      def transtruct_unannotated_type(val:Input, ctx:Ctx) -> Desired:
        if prefigure_fn: val = prefigure_fn(class_, val, ctx)

        # A member passes through unchanged. Note that this causes referential aliasing.
        # A standard collection class is exact: a subclass instance is rebuilt as the declared class.
        if type(val) is class_ or (not is_standard and isinstance(val, class_)): return val
        if rejects_atoms and isinstance(val, atom_types): raise _els_input_error(class_, val)
        if rejects_mappings and isinstance(val, Mapping): raise _els_input_error(class_, val)
        if checks_pairs and not hasattr(val, 'items'): return class_(self._iter_pairs(val, class_)) # type: ignore[call-arg]
        #^ As for the parameterized collection types, a pair failure propagates through the constructor unchanged,
        # and a failure of the constructor itself is replaced by the enclosing `try_transtruct`.
        return self._construct(class_, val, (val,))

      return transtruct_unannotated_type


  def transtructor_for_unannotated_namedtuple(self, class_:type[Desired], prefigure_fn:PrefigureFn|None
   ) -> TranstructFn[Desired]:

      def transtruct_unannotated_namedtuple(args:Any, ctx:Ctx) -> Desired:
        if prefigure_fn: args = prefigure_fn(class_, args, ctx)

        if isinstance(args, class_): return args # A member, including a subclass instance, passes through unchanged.

        if is_dataclass_instance(args): return self._construct(class_, args, kwargs=dataclass_asdict(args))
        if is_namedtuple(args): return self._construct(class_, args, kwargs=args._asdict())
        if isinstance(args, Mapping): return self._construct(class_, args, kwargs=args)

        if not isinstance(args, atom_types):
          try: it = iter(args)
          except TypeError: pass
          else: return self._construct(class_, args, it)

        return self._construct(class_, args, (args,)) # A single positional argument.

      return transtruct_unannotated_namedtuple


  def transtructor_for_annotated_class(self, class_:type[Desired], prefigure_fn:PrefigureFn|None,
   annotations:dict[str,TypeForm[Any]]) -> TranstructFn[Desired]:

    # Every non-ClassVar annotation is a constructible field, including underscore-prefixed names.
    # Annotate internal class-level state as ClassVar to exclude it from transtruction.
    constructor_annotations = { k:v for k, v in annotations.items()
      if k != 'return' and get_origin(v) != ClassVar }

    transtructors = { k: self.transtructor_for(v) for k, v in constructor_annotations.items() }

    # Plain annotation-only classes (have neither __init__ nor __new__) must be constructed manually.
    is_bare = class_.__init__ is object.__init__ and class_.__new__ is object.__new__

    strict = self.strict
    shows_input = self.shows_input

    def transtruct_annotated_class(args:Any, ctx:Ctx) -> Desired:
      if prefigure_fn: args = prefigure_fn(class_, args, ctx)

      if isinstance(args, class_): return args
      #^ A member, including a subclass instance, passes through unchanged. Note that this causes referential aliasing.

      if is_type_namedtuple(type(args)): args = args._asdict()
      elif is_dataclass_instance(args): args = dataclass_asdict(args)

      if isinstance(args, Mapping):
        typed_kwargs:dict[str,Any] = {}
        for idx, (name, val) in enumerate(args.items()):
          try: transtructor = transtructors[name]
          except KeyError:
            if strict:
              detail = f'unrecognized key at entry {idx}'
              if shows_input: detail += f': {_limited_repr(name, Any)}'
              raise TranstructorInputError(detail, class_, args) from None
            continue
          try: typed_kwargs[name] = transtructor(val, ctx)
          except TranstructorInputError as e:
            e._add_step(name, f'field {name!r}', class_)
            raise
        if is_bare: return _instantiate_bare(class_, constructor_annotations, typed_kwargs)
        return self._construct(class_, args, kwargs=typed_kwargs)

      if type(args) in primitive_transtructors or isinstance(args, atom_types): # Single primitive arg.
        # TODO: optimize by processing and passing directly?
        args = (args,)

      # Assume `args` is a positional argument sequence.
      try: args_it = iter(args)
      except TypeError as e: self._raise_replacement(e, 'input is not iterable', class_, args)
      typed_args:list[Any] = []
      for idx, (arg, pair) in enumerate(zip_longest(args_it, transtructors.items(), fillvalue=_exhausted)):
        if arg is _exhausted: break # Fewer arguments than fields; the constructor applies defaults or reports the omission.
        if pair is _exhausted:
          raise TranstructorInputError(f'argument {idx} exceeds the {len(transtructors)} declared fields', class_, args)
        name, transtructor = pair
        try: typed_args.append(transtructor(arg, ctx))
        except TranstructorInputError as e:
          e._add_step(name, f'argument {idx} (field {name!r})', class_)
          raise
      if is_bare: return _instantiate_bare(class_, constructor_annotations, dict(zip(constructor_annotations, typed_args)))
      return self._construct(class_, args, typed_args)

    return transtruct_annotated_class


  def transtructor_for_generic_type(self, desired_type:TypeForm[Desired], prefigure_fn:PrefigureFn|None, origin:TypeForm[Any],
   type_args:tuple[Any,...]) -> TranstructFn[Desired]:

    # The origin type is usually a runtime type, but more generally is a TypeForm (e.g. Union, Literal).
    # The type args are usually type forms, but can also be plain values (Literal members) or Ellipsis (sequence tuples).

    # The casts to object avoid false mypy unreachable warnings:
    # mypy treats Literal and Union as special forms that cannot overlap with TypeForm.
    if cast(object, origin) is Literal:
      return self.transtructor_for_literal_type(desired_type, prefigure_fn, type_args)

    if cast(object, origin) is Union:
      return self.transtructor_for_union_type(desired_type, prefigure_fn, frozenset(normalize_type_form(t) for t in type_args))

    assert isinstance(origin, type) # All other supported origins are runtime classes.

    if issubclass(origin, tuple):
      return self.transtructor_for_tuple_type(desired_type, prefigure_fn, origin, type_args)

    if issubclass(origin, (dict, frozendict)):
      is_counter = issubclass(origin, Counter) # Counter is a dict subclass.
      # `Counter[K]` takes one type argument; its values are counts.
      # Mapping input provides the counts and any other iterable provides elements to count.
      if is_counter:
        assert len(type_args) == 1
        key_type, val_type = type_args[0], int
      else:
        key_type, val_type = type_args
      key_ctor = self.transtructor_for(key_type)
      val_ctor = self.transtructor_for(val_type)

      construct:Callable[[Iterator[tuple[Any,Any]]],Any]
      if is_counter:
        construct = lambda items: origin(dict(items))
        #^ Counter counts the elements of a plain iterable, so it must receive the pairs as a mapping.
      elif issubclass(origin, defaultdict):
        default_factory = _default_factory_for(desired_type, val_type)
        construct = lambda items: origin(default_factory, items)
      else:
        construct = origin

      shows_input = self.shows_input

      def transtruct_dict(val:Input, ctx:Ctx) -> Any:
        if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)

        items_method = getattr(val, 'items', None)
        #^ Not `try: val.items()`, so that the work below is not done while an AttributeError is being handled.
        # An error raised there would be chained to the AttributeError, whose message is not known to be safe to show.
        if items_method is not None:
          items = items_method()
        else:
          if isinstance(val, atom_types): raise _els_input_error(desired_type, val)
          #^ Checked eagerly so that atom input raises the same error as it does for the other collection types.
          if is_counter: return origin(_transtruct_els(key_ctor, desired_type, val, ctx))
          items = self._iter_pairs(val, desired_type) # Attempt to use the value as an iterable of key-value pairs.

        def transtruct_items() -> Iterator[tuple[Any,Any]]:
          for idx, (k, v) in enumerate(items):
            try: tk = key_ctor(k, ctx)
            except TranstructorInputError as e:
              e._add_step(EntryKey(idx), f'key at entry {idx}', desired_type,
                detail=(f': {_limited_repr(k, key_type)}' if shows_input else ''))
              raise
            try: tv = val_ctor(v, ctx)
            except TranstructorInputError as e:
              e._add_step(EntryVal(idx), f'value at entry {idx}', desired_type,
                detail=(f'; key: {_limited_repr(k, key_type)}' if shows_input else ''))
              raise
            yield tk, tv

        return construct(transtruct_items())
        #^ An entry failure propagates through the constructor unchanged, with its notes.
        # A failure of the constructor itself, such as an unhashable key, is replaced by the enclosing `try_transtruct`.

      return transtruct_dict

    if issubclass(origin, (list, set, frozenset, deque)):
      assert len(type_args) == 1
      el_type = type_args[0]
      el_ttor = self.transtructor_for(el_type)

      def transtruct_collection(val:Input, ctx:Ctx) -> Any:
        if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
        return origin(_transtruct_els(el_ttor, desired_type, val, ctx))

      return transtruct_collection

    if origin is type:
      # `type[T]` converts like bare `type` and then requires the result to be a subclass of T.
      # This case must precede the Callable case below, because `type` is itself callable.
      assert len(type_args) == 1
      bound = normalize_type_form(type_args[0])

      def transtruct_type_arg(val:Input, ctx:Ctx) -> Any:
        if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
        result = self.transtruct_type(val, ctx)
        # A bound that is not a plain class, e.g. Any (which is a class but not a base of anything) or a TypeVar, is not checked.
        # TODO: an unresolved TypeVar bound arises from a field of a bare generic class, which is implicitly parameterized by
        # Any; once parameterized generic classes are supported, substitution should resolve the TypeVar before we get here.
        # TODO: check union bounds, e.g. `type[int|str]`, by accepting a subclass of any member.
        if bound is not Any and isinstance(bound, type) and not issubclass(result, bound):
          raise TranstructorInputError(f'expected a subclass of {bound.__qualname__}', desired_type, val)
        return result

      return transtruct_type_arg

    if issubclass(origin, Callable): # type: ignore[arg-type] # collections.abc.Callable is accepted by issubclass.
      # Callable values pass through unaltered; the signature is not checked, because runtime values do not carry one.

      def transtruct_callable(val:Input, ctx:Ctx) -> Any:
        if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
        if callable(val): return val
        raise TranstructorInputError('expected a callable value', desired_type, val)

      return transtruct_callable

    # TODO: support parameterized generic classes, e.g. `Holder[int]`, by substituting the type args for the class TypeVars
    # in the field annotations. Args containing unresolved TypeVars, e.g. `Holder[T]`, should be rejected as incorrect;
    # a bare generic class is already handled by the annotated class path and is equivalent to parameterizing with Any.
    raise TranstructorSchemaError(f'transtruction of generic type {desired_type} is not supported; origin: {origin}.')


  def transtructor_for_tuple_type(self, type_:TypeForm[Desired], prefigure_fn:PrefigureFn|None, rtt:type, types:tuple[Any,...]
   ) -> TranstructFn[Desired]:

    if len(types) == 2 and types[1] is Ellipsis:
      el_transtructor = self.transtructor_for(types[0])

      def transtruct_seq_tuple(args:Any, ctx:Ctx) -> Any:
        if prefigure_fn: args = prefigure_fn(type_, args, ctx)
        return rtt(_transtruct_els(el_transtructor, type_, args, ctx))

      return transtruct_seq_tuple

    # TODO: handle sequence tuple definitions.
    transtructors = tuple(self.transtructor_for(t) for t in types)

    def transtruct_tuple(args:Input, ctx:Ctx) -> Any: # TODO: improve type declaration to use Desired?
      if prefigure_fn: args = prefigure_fn(type_, args, ctx)

      typed_args:list[Any] = []
      for idx, (arg, transtructor) in enumerate(zip_longest(_iter_els(args, type_), transtructors, fillvalue=_exhausted)):
        if arg is _exhausted:
          raise TranstructorInputError(f'received {idx} elements for {len(transtructors)} element types', type_, args)
        if transtructor is _exhausted:
          raise TranstructorInputError(f'element {idx} exceeds the {len(transtructors)} element types', type_, args)
        try: typed_args.append(transtructor(arg, ctx))
        except TranstructorInputError as e:
          e._add_step(idx, f'element {idx}', type_)
          raise
      return rtt(typed_args)

    return transtruct_tuple


  def transtructor_for_union_type(self, desired_type:TypeForm[Desired], prefigure_fn:PrefigureFn|None,
   types:frozenset[TypeForm[Any]]) -> TranstructFn[Desired]:

    blank_is_none = self.blank_to_none and _blank_is_none(types)

    if len(types) == 2 and NoneType in types:
      variant_type = next(t for t in types if t is not NoneType)
      transtructor = self.transtructor_for(variant_type)

      def transtruct_optional(val:Input, ctx:Ctx) -> Any:
        if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
        if val is None: return None
        if blank_is_none and isinstance(val, str) and not val: return None
        return transtructor(val, ctx)

      return transtruct_optional

    non_primitive_types = types.difference(primitive_transtructors)
    is_primitive_member = _primitive_member_test(types)

    if len(non_primitive_types) > 1:
      return self.transtructor_for_union_with_selector(desired_type, prefigure_fn, non_primitive_types, is_primitive_member,
        blank_is_none=blank_is_none)

    if len(non_primitive_types) == 1:
      non_primitive_type = next(iter(non_primitive_types)) # Get the single variant.
      non_primitive_transtructor = self.transtructor_for(non_primitive_type)
    else:
      non_primitive_transtructor = None

    def transtruct_union(val:Input, ctx:Ctx) -> Any:
      if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
      if blank_is_none and isinstance(val, str) and not val: return None
      if is_primitive_member(val): return val
      if non_primitive_transtructor is not None: return non_primitive_transtructor(val, ctx)
      raise TranstructorInputError('value is not a member of the union', desired_type, val)

    return transtruct_union


  def transtructor_for_union_with_selector(self, desired_type:TypeForm[Desired], prefigure_fn:PrefigureFn|None,
   non_primitive_types:frozenset[TypeForm[Any]], is_primitive_member:Callable[[Any],bool], *,
   blank_is_none:bool) -> TranstructFn[Desired]:
    '''
    Unions with more than one non-primitive member cannot be resolved by trying members in turn;
    they require a selector to choose the member type from the input value.
    The selector is keyed on the union of just the non-primitive members,
    so a selector registered for `Circle|Rect` also serves `Circle|Rect|None` and `Circle|Rect|str`.
    '''
    sub_union:TypeForm[Any] = reduce(or_, sorted(non_primitive_types, key=str)) # Sort for deterministic construction; union forms hash and compare as sets.
    selector = self.selector_fn_for(sub_union)
    if selector is None:
      raise TranstructorSchemaError(
        f'{desired_type}: a union with multiple non-primitive members requires a selector registered for {sub_union}.')

    class_member_types = tuple(t for t in non_primitive_types if isinstance(t, type))

    def transtruct_union_with_selector(val:Input, ctx:Ctx) -> Any:
      if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
      if blank_is_none and isinstance(val, str) and not val: return None
      if is_primitive_member(val): return val
      member_type = normalize_type_form(selector(sub_union, val, ctx))
      # The selector must choose a member (or a subclass of a class member); in particular it must not return the union itself.
      if not (member_type in non_primitive_types or (isinstance(member_type, type) and issubclass(member_type, class_member_types))):
        raise TranstructorSelectorError(selector, member_type, sub_union)
      transtructor = self.transtructor_for(member_type)
      return transtructor(val, ctx)

    return transtruct_union_with_selector


  def transtructor_for_literal_type(self, desired_type:TypeForm[Desired], prefigure_fn:PrefigureFn|None,
   literal_args:tuple[Any,...]) -> TranstructFn[Desired]:

    # Pair each literal member with a transtructor for its type, so that soft inputs can be coerced, e.g. '1' for Literal[1].
    member_transtructors = tuple((a, self.transtructor_for(type(a))) for a in literal_args)

    def transtruct_literal(val:Input, ctx:Ctx) -> Any:
      if prefigure_fn: val = prefigure_fn(desired_type, val, ctx)
      # Compare types as well as values per PEP 586, so that e.g. True does not match Literal[1].
      for a in literal_args:
        if val == a and type(val) is type(a): return val
      for a, transtructor in member_transtructors:
        try: coerced = transtructor(val, ctx)
        except TranstructorInputError: continue
        if coerced == a and type(coerced) is type(a): return coerced
      raise TranstructorInputError('value does not match any literal member', desired_type, val)

    return transtruct_literal


  def selector(self, datatype:TypeForm[Any]) -> Callable[[SelectorFn],SelectorFn]:
    '''
    A function decorator that registers a selector function for the given desired (output) type form.
    Dispatch is on the desired type, not the input value.
    The selector is consulted whenever a value is transtructed to `datatype` or one of its subclasses;
    lookup walks the desired type's MRO.
    The selector is called with the current desired `datatype`, the raw input value, and the context, and returns the
    concrete type to construct; it must return `datatype`, a subclass of it, or the type it was passed.
    This is the method by which transtructors can handle polymorphic output, e.g. an attribute whose declared type
    is a union or base class.

    `datatype` may also be a union form; this is required for unions with more than one non-primitive member.
    Such a selector must return a member of the union (or a subclass of a class member), never the union itself.
    See the Transtructor class docstring for the union lookup rules.

    `datatype` is normalized before registration, so a `type X = ...` alias or an Annotated wrapper registers its underlying form.

    Registering a selector for `object` or `Any` raises TypeError.
    Lookup walks the MRO, so a selector for `object` would apply to every class,
    and a field declared `object` or `Any` promises to pass its input through unchanged.
    '''
    key = normalize_type_form(datatype)
    if key is object or key is Any:
      raise TypeError(f'selector cannot be registered for {datatype!r}; values of type `object` and `Any` pass through unchanged.')

    def selector_decorator(fn:SelectorFn) -> SelectorFn:
        self._selectors[key] = fn
        return fn
    return selector_decorator


  def prefigure(self, datatype:TypeForm[Any]) -> Callable[[PrefigureFn],PrefigureFn]:
    '''
    A function decorator that registers a prefigure function for the given desired (output) type form.
    Dispatch is on the desired type, not the input value: the prefigure is applied whenever a value is
    transtructed to `datatype` or one of its subclasses (lookup walks the desired type's MRO).
    The decorated function is called with the desired type, the raw input value, and the context, and returns input
    reshaped for the constructor (for example, a dict of keyword arguments).
    This is the method by which transtructors can handle misshapen or otherwise raw data.

    `datatype` may also be a non-class form such as a generic alias, union or Literal form. These forms are matched exactly.

    Primitive types such as `int` and `str` are converted without consulting prefigures, so registering one raises TypeError.
    This includes `object`: lookup walks the MRO, so a prefigure registered for it would instead apply to every other class.

    `datatype` is normalized before registration, so a `type X = ...` alias or an Annotated wrapper registers its underlying form.
    '''
    normalized = normalize_type_form(datatype)
    if normalized in primitive_transtructors:
      raise TypeError(f'prefigure cannot be registered for primitive type {datatype!r}; primitive conversion does not consult prefigures.')

    def prefigure_decorator(fn:PrefigureFn) -> PrefigureFn:
        self._prefigures[normalized] = fn
        return fn
    return prefigure_decorator


  @_cache
  def selector_fn_for(self, datatype:TypeForm[Any]) -> SelectorFn|None:
    '''
    Returns the selector function for the given desired type form, or None if no selector function is registered.
    This method uses the MRO of the desired type to find base class implementations, so a selector registered on a
    base class applies to its subclasses. Non-class forms such as unions have no MRO and are matched exactly.
    The exact form is tried first, so a selector registered for `list[str]` takes precedence over one registered for `list`.

    This method is cached per Transtructor instance because it is called repeatedly by the `transtruct_with_selector`
    closure.
    '''
    mro = (datatype, *getattr(datatype, '__mro__', ()))
    #^ A generic alias forwards `__mro__` to its origin class, so the alias itself must be tried explicitly.
    for t in mro:
      try: return self._selectors[t]
      except KeyError: pass
    return None


  def prefigure_fn_for(self, datatype:TypeForm[Any]) -> PrefigureFn|None:
    '''
    Returns the prefigure function for the given desired type form, or None if no prefigure function is registered.
    This method uses the MRO of the desired type to find base class implementations,
    so a prefigure registered on a base class applies to its subclasses.
    The exact form is tried first, so a prefigure registered for `list[str]` takes precedence over one registered for `list`.
    '''
    mro = (datatype, *getattr(datatype, '__mro__', ()))
    #^ A generic alias forwards `__mro__` to its origin class, so the alias itself must be tried explicitly.
    for t in mro:
      try: return self._prefigures[t]
      except KeyError: pass
    return None


  def _construct(self, class_:type[Desired], val:Input, args:Iterable[Any]=(), kwargs:Mapping[str,Any]=frozendict()) -> Desired:
    '''
    Call the constructor of `class_` with the given arguments, replacing any exception that it raises.
    `val` is the input that the arguments were derived from; it is described by the error.
    '''
    try: return class_(*args, **kwargs)
    except _transtructor_errors: raise # Raised by a constructor that itself calls a transtructor.
    except Exception as e: self._raise_replacement(e, f'constructor raised {type(e).__qualname__}', class_, val)


  def _iter_pairs(self, val:Input, desired_type:TypeForm[Any]) -> Iterator[tuple[Any,Any]]:
    '''
    Yield the key-value pairs of an input that is neither a mapping nor an atom, rejecting each element that is not a pair.
    An atom element is rejected explicitly, because a two-character string would otherwise unpack as a key and a value.
    '''
    for idx, item in enumerate(val):
      reason = f'expected a key-value pair at entry {idx}'
      if isinstance(item, atom_types): raise TranstructorInputError(reason, desired_type, item)
      try: k, v = item
      except (TypeError, ValueError) as e: self._raise_replacement(e, reason, desired_type, item)
      yield k, v


  def _parse_scalar[D](self, parse:Callable[[Any],D], v:Input, desired_type:type[D]) -> D:
    'Call the parser of a scalar type on the input, replacing any exception that it raises.'
    try: return parse(v)
    except _transtructor_errors: raise
    except Exception as e: self._raise_replacement(e, f'invalid {desired_type.__qualname__}', desired_type, v)


  def _raise_replacement(self, e:Exception, reason:str, desired_type:TypeForm[Any], val:Input) -> NoReturn:
    '''
    Raise the TranstructorInputError that replaces `e`. Call this from the `except` clause that caught `e`.

    `e` must be an exception that this module did not raise.
    It comes from a constructor, a prefigure, a selector, a parser or a method of the input.
    Its message may quote the input, so the `sensitive` option decides what the replacement reveals:
    * A sensitive transtructor keeps only the class of `e` and raises the replacement `from None`.
    * Any other transtructor also keeps the message of `e` and chains `e` as the cause.

    A TranstructorInputError or TranstructorSchemaError must not be passed to this function.
    Every `except Exception` clause that calls it is preceded by a clause that re-raises those two classes:
    * An input error is raised once, where the failure occurs, and each enclosing level annotates that same exception.
      A replacement would instead start with an empty path and no notes.
    * A schema error reports a programming error and must not become an input error.
    '''
    if self.shows_input:
      raise TranstructorInputError(reason, desired_type, val, cause_type=type(e), cause_message=str(e)) from e
    raise TranstructorInputError(reason, desired_type, val, cause_type=type(e)) from None


  def transtruct_bool(self, v:Input, ctx:Ctx) -> bool:
    _reject_standard_subclass(v, bool)
    return self._parse_scalar(bool_vals.__getitem__, v, bool)


  def transtruct_bytes(self, v:Input, ctx:Ctx) -> bytes:
    if type(v) is bytes: return v
    _reject_standard_subclass(v, bytes)
    raise TranstructorInputError(_unaccepted_type, bytes, v)


  def transtruct_int(self, v:Input, ctx:Ctx) -> int:
    if type(v) is int: return v
    _reject_standard_subclass(v, int)
    if type(v) is bool: raise TranstructorInputError(_unaccepted_type, int, v)
    if type(v) is float and not v.is_integer(): raise TranstructorInputError('non-integral float', int, v)
    return self._parse_scalar(int, v, int)


  def transtruct_float(self, v:Input, ctx:Ctx) -> float:
    if type(v) is float: return v
    _reject_standard_subclass(v, float)
    if type(v) is bool: raise TranstructorInputError(_unaccepted_type, float, v)
    return self._parse_scalar(float, v, float)


  def transtruct_None(self, v:Input, ctx:Ctx) -> None:
    if v is None: return None
    raise TranstructorInputError(_unaccepted_type, NoneType, v)


  def transtruct_object(self, v:Input, ctx:Ctx) -> object:
    return v


  def transtruct_str(self, v:Input, ctx:Ctx) -> str:
    if type(v) is str: return v
    _reject_standard_subclass(v, str)
    raise TranstructorInputError(_unaccepted_type, str, v)


  def transtruct_date(self, v:Input, ctx:Ctx) -> date:
    if type(v) is date: return v
    if type(v) is datetime: return v.date() # Truncate to a pure date.
    _reject_standard_subclass(v, date)
    if type(v) is str: return self._parse_scalar(date.fromisoformat, v, date)
    raise TranstructorInputError(_unaccepted_type, date, v)


  def transtruct_datetime(self, v:Input, ctx:Ctx) -> datetime:
    if type(v) is datetime: return v
    _reject_standard_subclass(v, datetime)
    if type(v) is str: return self._parse_scalar(datetime.fromisoformat, v, datetime)
    raise TranstructorInputError(_unaccepted_type, datetime, v)


  def transtruct_time(self, v:Input, ctx:Ctx) -> time:
    if type(v) is time: return v
    _reject_standard_subclass(v, time)
    if type(v) is str: return self._parse_scalar(time.fromisoformat, v, time)
    raise TranstructorInputError(_unaccepted_type, time, v)


  def transtruct_type(self, v:Any, ctx:Ctx) -> type:
    if isinstance(v, type): return v
    if type(v) is str:
      try: return named_types[v.lower()]
      except KeyError: pass
    raise TranstructorInputError('expected a type or a known type name', type, v)


class _BuildCache:
  '''
  The transtructor functions that one Transtructor method has built, keyed by desired type.
  See `Transtructor._build` for the handling of pending results.
  '''

  def __init__(self) -> None:
    self.done:dict[TypeForm[Any],TranstructFn[Any]] = {} # Finished results. Lookups read this without the build lock.
    self.pending:dict[TypeForm[Any],TranstructFn[Any]] = {} # Results of nested builds whose outermost build is in progress.

  def get(self, desired_type:TypeForm[Any]) -> TranstructFn[Any]|None:
    'Return the finished or pending function for the desired type, or None. The caller must hold the build lock.'
    return self.done.get(desired_type) or self.pending.get(desired_type)


def _forward_transtructor(cell:list[TranstructFn[Any]]) -> TranstructFn[Any]:
  '''
  Return a function that forwards to the transtructor function of a type that is still being built.
  This is what makes recursive types work: a reference back to such a type receives the forwarding function,
  because the real function does not exist yet. `transtructor_for` puts the real function in `cell` when the build completes.
  No transtructor function is called during a build, so the cell is filled before the first call.
  '''

  def transtruct_forward(val:Input, ctx:Ctx) -> Any:
    return cell[0](val, ctx)

  return transtruct_forward


def _instantiate_bare(class_:type[Desired], annotations:dict[str,TypeForm[Any]], typed_kwargs:dict[str,Any]) -> Desired:
  '''
  Instantiate an annotation-only class (no custom __init__ or __new__) and set converted values as attributes.
  Annotations absent from the input fall back to class-level defaults; an annotation with neither raises TranstructorInputError,
  consistent with the required-argument behavior of constructor-based classes.
  '''
  obj = class_()
  for name in annotations:
    try: val = typed_kwargs[name]
    except KeyError:
      if not hasattr(class_, name):
        raise TranstructorInputError(f'missing required key {name!r}', class_, typed_kwargs) from None
      continue
    setattr(obj, name, val)
  return obj


def _is_type_form_like(obj:Any) -> bool:
  'Return True if `obj` has the shape of a type form: None, a class, a type alias, or a parameterized or special form.'
  return obj is None or isinstance(obj, (type, TypeAliasType)) or get_origin(obj) is not None


def _default_factory_for(desired_type:TypeForm[Any], val_type:TypeForm[Any]) -> Callable[[],Any]:
  '''
  Return the default factory for a desired defaultdict type, inferred from its value type.
  The factory is the class of the value type: its origin if it is parameterized, otherwise the type itself.
  Calling the factory therefore produces the empty value of that class, e.g. `0` for `int` and `[]` for `list[str]`.
  A union with a None member is the exception: its factory is NoneType, so the default is None.
  None is the one member that a union designates as its absent value; no other union has an unambiguous default.

  Raise TranstructorSchemaError if the value type has no suitable class. The rejected cases are:
  * forms that are not classes, such as unions without a None member, Literal and Any;
  * fixed-length tuples such as `tuple[int,int]`, because the empty tuple does not satisfy them;
  * defaultdict types, because the nested default factory is not inferred;
  * classes whose constructor signature has a required parameter.

  The factory is never called here, because a constructor can have side effects.
  A class with no introspectable signature is accepted; in practice these are builtin types that take no required arguments.
  '''
  def error(reason:str) -> TranstructorSchemaError:
    return TranstructorSchemaError(f'cannot infer a default factory for {desired_type}: {reason}.')

  val_type = normalize_type_form(val_type)
  factory = get_origin(val_type) or val_type
  if cast(object, factory) is Union and NoneType in get_args(val_type): return NoneType
  if cast(object, factory) is Union or factory is Any or not isinstance(factory, type):
    raise error(f'value type {val_type} is not a class')
  if issubclass(factory, tuple):
    type_args = get_args(val_type)
    if type_args and not (len(type_args) == 2 and type_args[1] is Ellipsis):
      raise error(f'the empty tuple does not satisfy value type {val_type}')
  if issubclass(factory, defaultdict):
    raise error(f'value type {val_type} is itself a defaultdict')
  try: params = signature(factory).parameters.values()
  except (TypeError, ValueError): return factory
  required = [p.name for p in params if p.default is Parameter.empty and p.kind not in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD)]
  if required:
    raise error(f'{factory.__qualname__} requires arguments: {', '.join(required)}')
  #^ Checked here so that such a class fails now and not at the first missing key.
  return factory


def _blank_is_none(types:frozenset[TypeForm[Any]]) -> bool:
  '''
  Whether a blank input transtructs to None for a union of `types`, for a transtructor with `blank_to_none` set.
  The union must admit None, and no other member may accept the empty string as it is,
  so that a value that is already a member of the union passes through unchanged.
  '''
  return NoneType in types and not any(is_a('', t) for t in types if t is not NoneType)


def _primitive_member_test(types:frozenset[TypeForm[Any]]) -> Callable[[Any],bool]:
  '''
  Return a predicate for the values that pass through a union unaltered as members of its primitive members.
  A value must be of exactly a primitive member class, so that e.g. True is not a member of `int|str`;
  see `standard_scalar_types`. An Any or object member accepts every value.
  '''
  if Any in types or object in types: return lambda val: True
  member_classes = frozenset(t for t in types if t in primitive_transtructors)
  return lambda val: type(val) in member_classes


def _transtruct_els(el_ttor:TranstructFn[Any], container_type:TypeForm[Any], els:Input, ctx:Ctx) -> Iterator[Any]:
  '''
  Transtruct each element of an iterable.
  If an element fails, add a note to the exception giving the zero-based index of the failing element.
  '''
  for idx, el in enumerate(_iter_els(els, container_type)):
    try: yield el_ttor(el, ctx)
    except TranstructorInputError as e:
      e._add_step(idx, f'element {idx}', container_type)
      raise


def _iter_els(val:Input, desired_type:TypeForm[Any]) -> Iterator[Any]:
  'Return an iterator over the elements of an input collection, rejecting atom and mapping input.'
  if isinstance(val, atom_types) or isinstance(val, Mapping): raise _els_input_error(desired_type, val)
  return iter(val)


def _els_input_error(desired_type:TypeForm[Any], val:Input) -> TranstructorInputError:
  return TranstructorInputError('expected a collection of elements', desired_type, val)


def is_type_form_refinement(subtype:TypeForm[Any], T:TypeForm[Any]) -> bool:
  '''
  Return True if a selector result `subtype` is an acceptable refinement of type form `T`:
  equal to T, a member of T if T is a union (or a subclass of a class member), or a subclass of T.
  '''
  if subtype == T: return True
  if get_origin(T) is Union:
    members = get_args(T)
    if subtype in members: return True
    class_members = tuple(m for m in members if isinstance(m, type))
    return isinstance(subtype, type) and issubclass(subtype, class_members)
  return isinstance(subtype, type) and isinstance(T, type) and issubclass(subtype, T)


redacted_types:frozenset[type] = frozenset((SecretBytes, SecretStr))


class _Redacted:
  def __repr__(self) -> str: return '<redacted>'


_redacted = _Redacted()


def _redact_input(v:Any, desired_type:TypeForm[Any]) -> Any:
  desired_type = normalize_type_form(desired_type)
  if isinstance(desired_type, type) and desired_type in redacted_types: return _redacted

  origin = get_origin(desired_type)
  type_args = get_args(desired_type)
  if origin is Union:
    if any(_type_contains_redacted(t) for t in type_args): return _redacted
  elif isinstance(origin, type):
    if issubclass(origin, Mapping) and len(type_args) == 2 and isinstance(v, Mapping):
      key_type, val_type = type_args
      return {_redact_input(k, key_type): _redact_input(val, val_type) for k, val in v.items()}
    if issubclass(origin, tuple) and type_args and isinstance(v, (list, tuple)):
      if len(type_args) == 2 and type_args[1] is Ellipsis:
        return tuple(_redact_input(el, type_args[0]) for el in v)
      return tuple(_redact_input(el, el_type) for el, el_type in zip(v, type_args))
    if type_args and isinstance(v, (list, set)):
      el_type = type_args[0]
      return type(v)(_redact_input(el, el_type) for el in v)

  if isinstance(desired_type, type):
    try:
      init = getattr(desired_type, '__init__', None)
      annotations = get_type_hints(init) if init and init is not object.__init__ else {}
      annotations.pop('return', None)
      if not annotations: annotations = get_type_hints(desired_type)
    except (NameError, TypeError): return _redacted
    annotations = {k: t for k, t in annotations.items() if get_origin(t) is not ClassVar}
    if is_dataclass_instance(v): v = dataclass_asdict(v)
    elif is_namedtuple(v): v = v._asdict()
    if isinstance(v, Mapping):
      return {k: _redact_input(val, annotations.get(k, Any)) for k, val in v.items()}
    if annotations and isinstance(v, (list, tuple)):
      types = tuple(annotations.values())
      return tuple(_redact_input(val, types[idx] if idx < len(types) else Any) for idx, val in enumerate(v))
  if _type_contains_redacted(desired_type): return _redacted
  return v


def _type_contains_redacted(type_:TypeForm[Any], _visited:frozenset[int]=frozenset()) -> bool:
  type_ = normalize_type_form(type_)
  if isinstance(type_, type) and type_ in redacted_types: return True
  if id(type_) in _visited: return False # A recursive type alias; this form is already being searched.
  #^ Identity suffices, because unwrapping an alias returns the same object each time, and forms need not be hashable.
  visited = _visited | {id(type_)}
  return any(_type_contains_redacted(arg, visited) for arg in get_args(type_) if arg is not Ellipsis)


def _limited_repr(v:Any, desired_type:TypeForm[Any]) -> str:
  'Return the repr of `v`, truncated to 100 characters.'
  desc = repr(_redact_input(v, desired_type))
  if len(desc) >= 100: desc = f'{desc[:99]}…'
  return desc


_transtructor_errors = (TranstructorInputError, TranstructorSchemaError)

_unaccepted_type = 'input type is not accepted'


def _reject_standard_subclass(v:Input, desired_type:type) -> None:
  '''
  Raise an input error if `v` is an instance of a strict subclass of a standard scalar type.
  Such a value carries behavior that the declared type does not promise, and converting it could call overridden methods.
  '''
  if type(v) not in standard_scalar_types and isinstance(v, standard_scalar_classes):
    raise TranstructorInputError('input is an instance of a subclass of a standard scalar type', desired_type, v)


def bool_for_val(val:Any) -> bool:
  '''
  Return the corresponding boolean value for the small set of well-known bool, int, float and str values.
  Raises ValueError for all other arguments.
  '''
  try:
    return bool_vals[val]
  except Exception as e:
    raise ValueError(f'Expected bool; received {type(val).__qualname__}.') from (e if dbg_transtruct else None)


def opt_bool(val:Any) -> bool|None:
  if val in (None, ''): return None
  return bool_vals.get(val)


def opt_int(val:Any) -> int|None:
  if val in (None, ''): return None
  return int(val)


_exhausted = sentinel('_exhausted')
# The `zip_longest` fill value for positional input. None cannot serve, because it is a valid argument value.


atom_types:tuple[type,...] = (str, bytes, bytearray, memoryview)
'''
Input types that are iterable but are treated as single values.
An input of one of these types is never iterated to produce the elements of a desired collection type.
'''


_collection_bases:tuple[type,...] = (list, tuple, set, frozenset, dict, frozendict, deque)

standard_collection_types:frozenset[type] = frozenset(
  (Counter, defaultdict, deque, dict, frozendict, frozenset, list, set, tuple))
'''
The standard collection classes. A value transtructed to one of these is an instance of exactly the declared class:
a subclass instance is rebuilt from its elements. Any other class is a domain type,
for which a subclass instance is a member that passes through unchanged.
'''
# Bare (unparameterized) desired classes deriving from these construct by iterating their argument.


primitive_transtructors:dict[TypeForm[Any],ScalarMethod] = {
  Any: Transtructor.transtruct_object,
  bool: Transtructor.transtruct_bool,
  bytes: Transtructor.transtruct_bytes,
  float: Transtructor.transtruct_float,
  int: Transtructor.transtruct_int,
  NoneType: Transtructor.transtruct_None,
  object: Transtructor.transtruct_object,
  str: Transtructor.transtruct_str,
  type: Transtructor.transtruct_type,
}


# Scalar types whose default transtructor parses a canonical format but which, unlike primitives,
# allow a prefigure to reshape the raw input first. Keyed on the exact type (no MRO walk),
# so e.g. `datetime` does not resolve to `date`'s entry by inheritance.
standard_scalar_types:frozenset[type] = frozenset((bool, bytes, date, datetime, float, int, str, time))
'''
The standard scalar classes. A value transtructed to one of these is an instance of exactly the declared class.
An input that is an instance of a strict subclass of any of them is rejected, e.g. an IntEnum member for `int`.
A bool input is also rejected for `int` and `float`, despite being an int subclass. A datetime input for `date` is truncated.
'''

standard_scalar_classes:tuple[type,...] = tuple(standard_scalar_types) # For isinstance.


scalar_transtructors:dict[TypeForm[Any],ScalarMethod] = {
  date: Transtructor.transtruct_date,
  datetime: Transtructor.transtruct_datetime,
  time: Transtructor.transtruct_time,
}


named_types = {
  'blob': bytes,
  'bool': bool,
  'boolean': bool,
  'bytearray': bytearray,
  'bytes': bytes,
  'counter': Counter,
  'date': date,
  'datetime': datetime,
  'defaultdict': defaultdict,
  'deque': deque,
  'dict': dict,
  'double': float,
  'enum': str,
  'float': float,
  'frozendict': frozendict,
  'frozenset': frozenset,
  'id': int,
  'int': int,
  'integer': int,
  'list': list,
  'long': int,
  'None': type(None),
  'object': object,
  'set': set,
  'str': str,
  'string': str,
  'time': time,
  'tuple': tuple,
}


_bool_cap_items:list[tuple[str,bool]] = [
  ('True', True),
  ('False', False),
  ('Yes', True),
  ('No', False),
  ('On', True),
  ('Off', False),
  ('1', True),
  ('0', False),
  ('T', True),
  ('F', False),
  ('Y', True),
  ('N', False),
]


bool_str_vals:dict[str,bool] = dict([
  ('', False),
  *_bool_cap_items,
  *[(s.lower(), b) for (s, b) in _bool_cap_items],
  *[(s.upper(), b) for (s, b) in _bool_cap_items],
])


bool_vals:dict[Any,bool] = dict([
  (False, False),
  (True, True),
  (0, False), # Also matches 0.0.
  (1, True), # Also matches 1.0.
  *bool_str_vals.items(),
])


# Read once so CLI tools and local servers can opt into detailed errors without threading a policy through calls.
# Unset, empty, false-like and unrecognized values leave input diagnostics disabled.
dbg_transtruct = bool_str_vals.get(environ.get('PITHY_DBG_TRANSTRUCT', ''), False)


def _copy_error[E:Exception](error:E) -> E:
  '''
  Return a shallow copy of a transtructor error, keeping every attribute.

  The error classes define `__copy__` with this function because `copy.copy` otherwise builds the copy from `__reduce__`.
  Their `__reduce__` is meant for pickling and replaces unpicklable attributes with placeholders.
  A copy stays in the same process, so it has no need for the replacement.
  '''
  copy:E = Exception.__new__(type(error), *error.args)
  copy.__dict__.update(error.__dict__)
  return copy


def _reduce_error(error:Exception, **placeholders:Any) -> tuple[Any,...]:
  '''
  Return the `__reduce__` value for a transtructor error.
  `placeholders` maps the name of each attribute that might not be picklable to the value that replaces it in that case.

  The default reduction rebuilds an exception by calling its class with `args`, which holds only the message.
  That fails for these classes because `__init__` requires other arguments, so this rebuilds without calling `__init__`.
  The state is the instance dict, which includes the notes.
  '''
  state = dict(error.__dict__)
  for name, placeholder in placeholders.items():
    try: pickle_dumps(state[name])
    except Exception: state[name] = placeholder
    #^ Pickling the whole error would raise for the same value, so the trial costs little and decides exactly.
  return (Exception.__new__, (type(error), *error.args), state)
