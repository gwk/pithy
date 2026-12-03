# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from enum import Enum
from functools import wraps
from http import HTTPStatus
from traceback import format_exception
from types import NoneType
from typing import Annotated, Any, ClassVar, Literal, TypeForm, TypeVar
from urllib.parse import urlencode

from pithy.transtruct import Transtructor
from pithy.web.endpoint import _unwrap_field_type, Endpoint, get_endpoint
from pithy.web.errors import BadRequestError, MethodNotAllowedError, ResponseError
from pithy.web.request import Request, UploadedFile
from pithy.web.requestconn import BodyTooLargeError, BytesConn
from pithy.web.response import Response
from pithy.web.router import Router
from utest import utest, utest_exc, utest_run, utest_val


def _make_request(query:dict[str,str|int|list[str]]|None=None, *, media_type:str='', body:bytes=b'') -> Request:
  query_str = urlencode(query, doseq=True) if query else '' # doseq expands list values into repeated keys.
  headers:dict[str,str] = {}
  if media_type:
    headers['content-type'] = media_type
  content_length = len(body) if body else None
  conn = BytesConn(body) if media_type else None
  # A body implies POST; GET, HEAD and DELETE requests reject bodies.
  return Request(method=('POST' if media_type else 'GET'), scheme='http', host='localhost', port=80, raw_path='/',
    query_str=query_str, headers=headers, client_addr=('127.0.0.1', 0), content_length=content_length, conn=conn)


def _method_request(method:str, query:dict[str,str|int|list[str]]|None=None, *, media_type:str='', body:bytes=b'') -> Request:
  req = _make_request(query, media_type=media_type, body=body)
  return replace(req, method=method)


# _unwrap_field_type: analyze into (field_type, is_optional, multi_type).
utest((int, False, None), _unwrap_field_type, int)
utest((int|None, True, None), _unwrap_field_type, int|None)
utest((list[int], False, list), _unwrap_field_type, list[int])
utest((list[int]|None, True, list), _unwrap_field_type, list[int]|None)
utest((str|None, True, None), _unwrap_field_type, str|None)

# Literal, Annotated and alias type forms are decomposed like any other type form.
type _Ids = list[int]
type _OptName = str|None

utest((Literal['a','b'], False, None), _unwrap_field_type, Literal['a','b'])
utest((Literal['a','b']|None, True, None), _unwrap_field_type, Literal['a','b']|None)
utest((list[Literal['a','b']], False, list), _unwrap_field_type, list[Literal['a','b']])
utest((list[Literal['a','b']]|None, True, list), _unwrap_field_type, list[Literal['a','b']]|None)
utest((int, False, None), _unwrap_field_type, Annotated[int,'meta'])
utest((list[int], False, list), _unwrap_field_type, Annotated[list[int],'meta'])
utest((list[int], False, list), _unwrap_field_type, _Ids)
# The alias union member is not expanded by top-level normalization; is_a normalizes members recursively during validation.
utest((_Ids|None, True, list), _unwrap_field_type, _Ids|None)
utest((str|None, True, None), _unwrap_field_type, _OptName)
utest((NoneType, False, None), _unwrap_field_type, None)

# A union field type is converted as a whole; only the outer type form sets the optional and multi-value flags.
utest((int|str, False, None), _unwrap_field_type, int|str)
utest((int|str|None, True, None), _unwrap_field_type, int|str|None)
utest((list[int]|int, False, None), _unwrap_field_type, list[int]|int)
# Accepted here even though the transtructor will require a selector for it when converters are resolved.
utest((list[int]|list[str], False, None), _unwrap_field_type, list[int]|list[str])

# Variadic tuple, set and frozenset fields are multi-value; other collection types, including fixed-length tuples, are not.
utest((tuple[int,...], False, tuple), _unwrap_field_type, tuple[int,...])
utest((set[int], False, set), _unwrap_field_type, set[int])
utest((frozenset[str]|None, True, frozenset), _unwrap_field_type, frozenset[str]|None)
utest((tuple[int,int], False, None), _unwrap_field_type, tuple[int,int])
utest((dict[str,int], False, None), _unwrap_field_type, dict[str,int])

# Rejected type forms.
utest_exc(TypeError, _unwrap_field_type, list[int,str]) # type: ignore[misc] # Unsupported multi-parameter list (invalid statically).
utest_exc(TypeError, _unwrap_field_type, Callable[[int],int]) # Callables would pass the raw request value through unconverted.
utest_exc(TypeError, _unwrap_field_type, type[int]) # Likewise; the origin of `type[T]` is callable.
utest_exc(TypeError, _unwrap_field_type, TypeVar('T')) # Not a constructible type form.
utest_exc(TypeError, _unwrap_field_type, set[list[int]]) # Set elements must be hashable.
utest_exc(TypeError, _unwrap_field_type, frozenset[dict[str,int]]|None)


# Basic field types.

class IntEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    id:int
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.id}')
  class Post:
    id:int
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.id}')


class MultiFieldEndpoint(Endpoint):
  class Get:
    name:str
    count:int
    ratio:float
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.name},{fields.count},{fields.ratio}')


class OptionalEndpoint(Endpoint):
  class Get:
    name:str
    tag:str|None
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.name},{fields.tag}')


class DateEndpoint(Endpoint):
  class Get:
    d:date
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.d}')


class DatetimeEndpoint(Endpoint):
  class Get:
    dt:datetime
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.dt}')


class TimeEndpoint(Endpoint):
  class Get:
    t:time
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.t}')


class BoolEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    flag:bool
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.flag}')
  class Post:
    flag:bool
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.flag}')


def fields_of(ep:Endpoint) -> Any:
  'Return the private fields object of a constructed endpoint, untyped.'
  return ep._fields_obj


def endpoint_fields(cls:type[Endpoint], **kwargs:str) -> dict[str,Any]:
  'Construct an endpoint with query params, prepare it, and return the populated field values.'
  request = _make_request(query=dict(kwargs))
  ep = cls(request=request, path_params={})
  ep.prepare_for_request(request)
  return {k: getattr(ep._fields_obj, k) for k in ep._fields}


# Field parsing from string params; endpoint_fields fills them from the query.
utest(dict(id=42), endpoint_fields, IntEndpoint, id='42')
utest(dict(name='alice', count=3, ratio=1.5), endpoint_fields, MultiFieldEndpoint, name='alice', count='3', ratio='1.5')
utest(dict(name='alice', tag='admin'), endpoint_fields, OptionalEndpoint, name='alice', tag='admin')
utest(dict(name='alice', tag=None), endpoint_fields, OptionalEndpoint, name='alice')
utest(dict(d=date(2026, 3, 14)), endpoint_fields, DateEndpoint, d='2026-03-14')
utest(dict(dt=datetime(2026, 3, 14, 12, 0)), endpoint_fields, DatetimeEndpoint, dt='2026-03-14T12:00:00')
utest(dict(t=time(12, 30)), endpoint_fields, TimeEndpoint, t='12:30:00')

# Error cases.
utest_exc(ResponseError, endpoint_fields, IntEndpoint) # Missing required param.
utest_exc(ResponseError, endpoint_fields, IntEndpoint, id='abc') # Bad conversion at construction.
utest_exc(ResponseError, endpoint_fields, IntEndpoint, id='5', extra='ignored') # Excess query param.

# Bool field from various strings.
@utest_run
def _() -> None:
  for s in ('true', '1', 'yes'):
    ep = BoolEndpoint(_make_request(), path_params=dict(flag=s))
    utest_val(True, fields_of(ep).flag, desc=f'bool from {s!r}')
  for s in ('false', '0', 'no', ''):
    ep = BoolEndpoint(_make_request(), path_params=dict(flag=s))
    utest_val(False, fields_of(ep).flag, desc=f'bool from {s!r}')


# Invalid bool string raises BadRequestError (inherited from the tightened transtruct_bool).
utest_exc(ResponseError, BoolEndpoint, _make_request(), dict(flag='maybe'))


# Underscore-prefixed names are ordinary fields within a fields class namespace.

class UnderscoreFieldEndpoint(Endpoint):
  class Get:
    name:str
    _debug:bool|None
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.name},{fields._debug}')


utest(dict(name='a', _debug=True), endpoint_fields, UnderscoreFieldEndpoint, name='a', _debug='1')
utest(dict(name='a', _debug=None), endpoint_fields, UnderscoreFieldEndpoint, name='a')


# Custom per-field-name converters.

class Color(Enum):
  red = 'red'
  green = 'green'
  blue = 'blue'


def _parse_color(raw:str) -> Color:
  return Color(raw)


class CustomConverterEndpoint(Endpoint):
  converters = {'color': _parse_color}
  class Get:
    color:Color

  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.color.value}')


utest(dict(color=Color.red), endpoint_fields, CustomConverterEndpoint, color='red')
utest_exc(ResponseError, CustomConverterEndpoint, _make_request(), dict(color='purple'))


# A converter for a multi-value field whose input type is a list receives the whole normalized list,
# so it can control the list shape.

def _dedupe_tags(raw:list[str]) -> list[str]:
  return sorted(set(raw))


class ListConverterEndpoint(Endpoint):
  max_body_bytes = 1024
  converters = {'tags': _dedupe_tags}
  class Post:
    tags:list[str]

  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.tags}')


# Direct subclassing is enforced: intermediate Endpoint subclasses raise TypeError.

def _make_sub_subclass() -> type[Endpoint]:
  class SubIntEndpoint(IntEndpoint):
    pass
  return SubIntEndpoint

utest_exc(TypeError, _make_sub_subclass)


# Public annotations belong in an inner fields class; a stray field annotation on the endpoint body raises TypeError.

def _make_stray_annotation_endpoint() -> type[Endpoint]:
  class StrayAnnotationEndpoint(Endpoint):
    name:str
  return StrayAnnotationEndpoint

utest_exc(TypeError, _make_stray_annotation_endpoint)


# An inner fields class must derive directly from object.

class _FieldsBase:
  x:int

def _make_derived_fields_endpoint() -> type[Endpoint]:
  class DerivedFieldsEndpoint(Endpoint):
    class Get(_FieldsBase):
      y:int
  return DerivedFieldsEndpoint

utest_exc(TypeError, _make_derived_fields_endpoint)


# Every endpoint must define at least one handler method, and an inner fields class requires its handler.

def _make_no_handler_endpoint() -> type[Endpoint]:
  class NoHandlerEndpoint(Endpoint):
    'No handler methods.'
  return NoHandlerEndpoint

utest_exc(TypeError, _make_no_handler_endpoint)


def _make_missing_handler_endpoint() -> type[Endpoint]:
  class MissingHandlerEndpoint(Endpoint):
    class Post:
      x:int
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return MissingHandlerEndpoint

utest_exc(TypeError, _make_missing_handler_endpoint)


# Names from the single-schema design and non-dispatched HTTP methods are rejected with migration hints.

def _make_obsolete_fields_endpoint() -> type[Endpoint]:
  class ObsoleteFieldsEndpoint(Endpoint):
    class Fields:
      x:int
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return ObsoleteFieldsEndpoint

utest_exc(TypeError, _make_obsolete_fields_endpoint)


def _make_obsolete_handle_endpoint_endpoint() -> type[Endpoint]:
  class ObsoleteHandleEndpoint(Endpoint):
    def handle_endpoint(self, request:Request, fields:None) -> Response:
      return Response()
  return ObsoleteHandleEndpoint

utest_exc(TypeError, _make_obsolete_handle_endpoint_endpoint)


def _make_obsolete_methods_endpoint() -> type[Endpoint]:
  class ObsoleteMethodsEndpoint(Endpoint):
    methods = 'POST'
    def post(self, request:Request, fields:None) -> Response:
      return Response()
  return ObsoleteMethodsEndpoint

utest_exc(TypeError, _make_obsolete_methods_endpoint)


def _make_head_handler_endpoint() -> type[Endpoint]:
  class HeadHandlerEndpoint(Endpoint):
    def get(self, request:Request, fields:None) -> Response:
      return Response()
    def head(self, request:Request, fields:None) -> Response:
      return Response()
  return HeadHandlerEndpoint

utest_exc(TypeError, _make_head_handler_endpoint)


# The hook signature and annotations are validated at class definition time.

def _make_bad_handler_signature_endpoint() -> type[Endpoint]:
  class BadHandlerSignatureEndpoint(Endpoint):
    def get(self, request:Request) -> Response: # type: ignore[override] # Intentionally malformed.
      return Response()
  return BadHandlerSignatureEndpoint

utest_exc(TypeError, _make_bad_handler_signature_endpoint)


def _make_unannotated_handler_fields_endpoint() -> type[Endpoint]:
  class UnannotatedHandlerFieldsEndpoint(Endpoint):
    def get(self, request:Request, fields) -> Response: # type: ignore[no-untyped-def] # Intentionally malformed.
      return Response()
  return UnannotatedHandlerFieldsEndpoint

utest_exc(TypeError, _make_unannotated_handler_fields_endpoint)


def _make_wrong_handler_fields_endpoint() -> type[Endpoint]:
  class WrongHandlerFieldsEndpoint(Endpoint):
    class Get:
      x:int
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return WrongHandlerFieldsEndpoint

utest_exc(TypeError, _make_wrong_handler_fields_endpoint)


def _make_wrong_handler_request_endpoint() -> type[Endpoint]:
  class WrongHandlerRequestEndpoint(Endpoint):
    def get(self, request:object, fields:None) -> Response:
      return Response()
  return WrongHandlerRequestEndpoint

utest_exc(TypeError, _make_wrong_handler_request_endpoint)


def _make_wrong_handler_return_endpoint() -> type[Endpoint]:
  class WrongHandlerReturnEndpoint(Endpoint):
    def get(self, request:Request, fields:None) -> object: # type: ignore[override] # Intentionally malformed.
      return object()
  return WrongHandlerReturnEndpoint

utest_exc(TypeError, _make_wrong_handler_return_endpoint)


# Handlers must be plain synchronous functions; the dispatcher calls them as bound methods and returns the result directly.

def _make_async_handler_endpoint() -> type[Endpoint]:
  class AsyncHandlerEndpoint(Endpoint):
    async def get(self, request:Request, fields:None) -> Response: # type: ignore[override] # Intentionally malformed.
      return Response()
  return AsyncHandlerEndpoint

def _make_generator_handler_endpoint() -> type[Endpoint]:
  class GeneratorHandlerEndpoint(Endpoint):
    def get(self, request:Request, fields:None) -> Response: # type: ignore[misc] # Intentionally malformed.
      yield Response()
  return GeneratorHandlerEndpoint

def _make_async_expect_endpoint() -> type[Endpoint]:
  class AsyncExpectEndpoint(Endpoint):
    async def expect_100_continue(self, request:Request, fields:None) -> Response: # type: ignore[override] # Intentionally malformed.
      return Response(status=HTTPStatus.CONTINUE)
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return AsyncExpectEndpoint

def _make_static_handler_endpoint() -> type[Endpoint]:
  class StaticHandlerEndpoint(Endpoint):
    @staticmethod
    def get(self:Endpoint, request:Request, fields:None) -> Response: # type: ignore[override] # Intentionally malformed.
      return Response()
  return StaticHandlerEndpoint

def _make_class_handler_endpoint() -> type[Endpoint]:
  class ClassHandlerEndpoint(Endpoint):
    @classmethod
    def get(cls, request:Request, fields:None) -> Response: # Intentionally malformed; mypy accepts the override.
      return Response()
  return ClassHandlerEndpoint

sync_msg = 'must be a synchronous function, not a coroutine or generator function.'
for make_fn, handler_name, msg in [
  (_make_async_handler_endpoint, 'AsyncHandlerEndpoint.get', sync_msg),
  (_make_generator_handler_endpoint, 'GeneratorHandlerEndpoint.get', sync_msg),
  (_make_async_expect_endpoint, 'AsyncExpectEndpoint.expect_100_continue', sync_msg),
  (_make_static_handler_endpoint, 'StaticHandlerEndpoint.get', 'must be a plain method; received staticmethod.'),
  (_make_class_handler_endpoint, 'ClassHandlerEndpoint.get', 'must be a plain method; received classmethod.'),
]:
  utest_exc(TypeError(f'{make_fn.__qualname__}.<locals>.{handler_name} {msg}'), make_fn)


def _make_handle_request_override_endpoint() -> type[Endpoint]:
  class HandleRequestOverrideEndpoint(Endpoint):
    def handle_request(self, request:Request) -> Response:
      return Response()
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return HandleRequestOverrideEndpoint

utest_exc(TypeError, _make_handle_request_override_endpoint)


# A `fields` annotation in the endpoint body is a stray public annotation like any other.

def _make_fields_annotation_endpoint() -> type[Endpoint]:
  class FieldsAnnotationEndpoint(Endpoint):
    class Get:
      x:int
    fields:Get
    def get(self, request:Request, fields:Get) -> Response:
      return Response()
  return FieldsAnnotationEndpoint

utest_exc(TypeError, _make_fields_annotation_endpoint)


# The expect_100_continue hook receives the path and query fields of whichever method is being handled,
# so its fields parameter is annotated as the union of every handler's fields class.

class ExpectEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    x:int
  def expect_100_continue(self, request:Request, fields:None|Post) -> Response:
    if isinstance(fields, self.Post) and fields.x < 0: return Response(status=HTTPStatus.BAD_REQUEST)
    return Response(status=HTTPStatus.CONTINUE)
  def get(self, request:Request, fields:None) -> Response:
    return Response(body='get')
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.x}')


@utest_run
def _() -> None:
  'Endpoint: expect_100_continue can reject a request from its query fields before the body is read.'
  req = _method_request('POST', dict(x='-1'))
  utest_val(HTTPStatus.BAD_REQUEST, ExpectEndpoint(req, {}).handle_expect_100_continue(req).status)
  req = _method_request('POST', dict(x='1'))
  utest_val(HTTPStatus.CONTINUE, ExpectEndpoint(req, {}).handle_expect_100_continue(req).status)
  req = _method_request('GET')
  utest_val(HTTPStatus.CONTINUE, ExpectEndpoint(req, {}).handle_expect_100_continue(req).status)


def _make_partial_expect_annotation_endpoint() -> type[Endpoint]:
  class PartialExpectAnnotationEndpoint(Endpoint):
    class Post:
      x:int
    def expect_100_continue(self, request:Request, fields:Post) -> Response: # Omits None for get.
      return Response(status=HTTPStatus.CONTINUE)
    def get(self, request:Request, fields:None) -> Response:
      return Response()
    def post(self, request:Request, fields:Post) -> Response:
      return Response()
  return PartialExpectAnnotationEndpoint

utest_exc(TypeError, _make_partial_expect_annotation_endpoint)


def _make_handle_expect_override_endpoint() -> type[Endpoint]:
  class HandleExpectOverrideEndpoint(Endpoint):
    def handle_expect_100_continue(self, request:Request) -> Response:
      return Response(status=HTTPStatus.CONTINUE)
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return HandleExpectOverrideEndpoint

utest_exc(TypeError, _make_handle_expect_override_endpoint)


# Shared converters are composed as plain dicts in the class body; there is no converter inheritance.

def _upper(raw:str) -> str:
  return raw.upper()


color_converters:dict[str,Callable[[Any],object]] = {'color': _parse_color}

class ComposedConverterEndpoint(Endpoint):
  converters = color_converters | {'name': _upper}
  class Get:
    color:Color
    name:str
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.color.value},{fields.name}')


utest(dict(color=Color.green, name='TEST'), endpoint_fields, ComposedConverterEndpoint, color='green', name='test')


# A converter must name a declared field.

def _make_undeclared_converter_endpoint() -> type[Endpoint]:
  class UndeclaredConverterEndpoint(Endpoint):
    converters = {'colour': _parse_color}
    class Get:
      color:Color
    def get(self, request:Request, fields:Get) -> Response:
      return Response()
  return UndeclaredConverterEndpoint

utest_exc(TypeError, _make_undeclared_converter_endpoint)


# A converter shared by several fields classes requires the same-named fields to agree on type.

class SharedConverterEndpoint(Endpoint):
  max_body_bytes = 1024
  converters = {'color': _parse_color}
  class Get:
    color:Color
  class Post:
    color:Color
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=fields.color.value)
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=fields.color.value)


def _make_mistyped_shared_converter_endpoint() -> type[Endpoint]:
  class MistypedSharedConverterEndpoint(Endpoint):
    converters = {'color': _parse_color}
    class Get:
      color:Color
    class Post:
      color:str
    def get(self, request:Request, fields:Get) -> Response:
      return Response()
    def post(self, request:Request, fields:Post) -> Response:
      return Response()
  return MistypedSharedConverterEndpoint

utest_exc(TypeError, _make_mistyped_shared_converter_endpoint)


# Set and frozenset fields: multi-value fields that collapse duplicates, as `set()` does.

Channel = Literal['email', 'sms', 'push']

class SetEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    channels:set[Channel]
  def get(self, request:Request, fields:Get) -> Response:
    return Response()
  class Post:
    channels:set[Channel]
    tags:frozenset[str]|None
    ids:tuple[int,...]|None
    point:tuple[int,int]|None
  def post(self, request:Request, fields:Post) -> Response:
    return Response()


def set_fields(body:str, media_type:str='application/x-www-form-urlencoded') -> dict[str,Any]:
  'Construct and prepare a SetEndpoint POST from a body, returning its field values.'
  req = _make_request(media_type=media_type, body=body.encode())
  ep = SetEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  return {k: getattr(ep._fields_obj, k) for k in ep._fields}


@utest_run
def _() -> None:
  'Endpoint: set and frozenset fields collect repeated form keys, collapsing duplicates.'
  utest(dict(channels={'email', 'push'}, tags=None, ids=None, point=None), set_fields, 'channels=email&channels=push')
  utest(dict(channels={'email'}, tags=frozenset({'a'}), ids=None, point=None), set_fields,
    'channels=email&channels=email&tags=a')
  utest(dict(channels=set(), tags=frozenset(), ids=None, point=None), set_fields, 'channels=%00&tags=%00') # The empty set.
  # Empty strings remain elements.
  utest(dict(channels={'sms'}, tags=frozenset({''}), ids=None, point=None), set_fields, 'channels=sms&tags=')
  utest_exc(BadRequestError, set_fields, 'channels=fax')
  utest_exc(BadRequestError, set_fields, 'channels=%00&channels=sms')
  utest_exc(BadRequestError, set_fields, '') # A required set field must be submitted.


@utest_run
def _() -> None:
  'Endpoint: set fields from JSON require an array; null fills an optional set field with None.'
  utest(dict(channels={'sms'}, tags=None, ids=None, point=None), set_fields, '{"channels":["sms","sms"],"tags":null}',
    'application/json')
  utest_exc(BadRequestError, set_fields, '{"channels":"sms"}', 'application/json')


@utest_run
def _() -> None:
  'Endpoint: a variadic tuple field is multi-value and keeps order and duplicates; a fixed-length tuple is a single value.'
  utest(dict(channels={'sms'}, tags=None, ids=(3, 1, 3), point=None), set_fields, 'channels=sms&ids=3&ids=1&ids=3')
  utest(dict(channels={'sms'}, tags=None, ids=(2,), point=None), set_fields, 'channels=sms&ids=2')
  utest(dict(channels={'sms'}, tags=None, ids=(), point=None), set_fields, 'channels=sms&ids=%00')
  utest(dict(channels={'sms'}, tags=None, ids=(1, 2), point=(3, 4)), set_fields,
    '{"channels":["sms"],"ids":[1,2],"point":[3,4]}', 'application/json')
  utest_exc(BadRequestError, set_fields, 'channels=sms&point=3&point=4') # A fixed-length tuple rejects a repeated key.
  utest_exc(BadRequestError, set_fields, '{"channels":["sms"],"ids":2}', 'application/json')


@utest_run
def _() -> None:
  'Endpoint: set fields collect repeated query keys.'
  req = _make_request(query=dict(channels=['push', 'email', 'push']))
  ep = SetEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val({'push', 'email'}, fields_of(ep).channels)


@utest_run
def _() -> None:
  'Router: a route param cannot fill a set field.'
  utest_exc(TypeError("Route '/{channels}': SetEndpoint.Get.channels: a path param cannot fill a multi-value field."),
    Router, {'/{channels}': SetEndpoint}, default_public=True)


# Typed converter input: raw values are transtructed to the annotated parameter type before the converter is called.

def _drop_blank(raw:set[str]) -> set[str]:
  return {el for el in raw if el}


def _double(raw:int) -> int:
  return raw * 2


def _parse_opt_color(raw:str|None) -> Color|None:
  return Color(raw) if raw else None


def _double_opt(raw:int|None) -> int|None:
  return None if raw is None else raw * 2


class _ColorParser:
  @classmethod
  def parse(cls, raw:str) -> Color:
    return Color(raw)


class TypedConverterEndpoint(Endpoint):
  max_body_bytes = 1024
  converters = {'color': _ColorParser.parse, 'count': _double, 'opt_count': _double_opt, 'opt': _parse_opt_color,
    'strict_opt': _parse_color, 'colors': _parse_color, 'opt_colors': _parse_color, 'color_set': _parse_color,
    'color_seq': _parse_color, 'sorted_set': _drop_blank}
  class Post:
    color_seq:tuple[Color,...]|None
    color_set:frozenset[Color]|None
    sorted_set:set[str]|None
    color:Color|None
    count:int|None
    opt_count:int|None
    opt:Color|None
    strict_opt:Color|None
    colors:list[Color]|None
    opt_colors:list[Color]|None
  def post(self, request:Request, fields:Post) -> Response:
    return Response()


def typed_converter_fields(body:str, media_type:str='application/x-www-form-urlencoded') -> dict[str,Any]:
  'Construct and prepare a TypedConverterEndpoint from a body, returning the field values that are not None.'
  req = _make_request(media_type=media_type, body=body.encode())
  ep = TypedConverterEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  return {k: v for k in ep._fields if (v := getattr(ep._fields_obj, k)) is not None}


@utest_run
def _() -> None:
  'Endpoint: a converter receives its raw value transtructed to its annotated input type.'
  utest(dict(color=Color.red, count=8), typed_converter_fields, 'color=red&count=4')
  utest(dict(color=Color.red, count=8), typed_converter_fields, '{"color":"red","count":4}', 'application/json')
  utest_exc(BadRequestError, typed_converter_fields, '{"color":3}', 'application/json') # A str input rejects a JSON number.
  utest_exc(BadRequestError, typed_converter_fields, 'count=x') # Rejected by the input type before the converter is called.
  utest_exc(BadRequestError, typed_converter_fields, 'color=red&color=blue') # The repeat rule precedes conversion.


@utest_run
def _() -> None:
  'Endpoint: blank values follow the converter input type, not the field type.'
  utest({}, typed_converter_fields, 'opt_count=') # `int|None` input: the empty string becomes None.
  utest(dict(opt_count=6), typed_converter_fields, 'opt_count=3')
  utest({}, typed_converter_fields, 'opt=') # `str|None` input: the converter receives '' and maps it to None itself.
  utest(dict(opt=Color.blue), typed_converter_fields, 'opt=blue')
  utest({}, typed_converter_fields, '{"opt":null}', 'application/json')
  utest_exc(BadRequestError, typed_converter_fields, 'strict_opt=') # `str` input: the converter receives '' and rejects it.
  utest_exc(BadRequestError, typed_converter_fields, '{"strict_opt":null}', 'application/json') # `str` input rejects null.


@utest_run
def _() -> None:
  'Endpoint: a list field converter with a non-list input type is called for each element.'
  utest(dict(colors=[Color.red, Color.blue]), typed_converter_fields, 'colors=red&colors=blue')
  utest(dict(colors=[Color.green]), typed_converter_fields, 'colors=green')
  utest(dict(colors=[]), typed_converter_fields, 'colors=%00')
  utest(dict(colors=[Color.red]), typed_converter_fields, '{"colors":["red"]}', 'application/json')
  utest({}, typed_converter_fields, '{"opt_colors":null}', 'application/json') # Null skips the element converter.
  utest_exc(BadRequestError, typed_converter_fields, 'colors=red&colors=purple')
  utest_exc(BadRequestError, typed_converter_fields, '{"colors":"red"}', 'application/json')


@utest_run
def _() -> None:
  'Endpoint: an element converter for a set field collects into the field container; a set input takes the whole set.'
  utest(dict(color_set=frozenset({Color.red, Color.blue})), typed_converter_fields,
    'color_set=red&color_set=blue&color_set=red')
  utest(dict(color_set=frozenset()), typed_converter_fields, 'color_set=%00')
  utest(dict(color_seq=(Color.red, Color.red)), typed_converter_fields, 'color_seq=red&color_seq=red')
  utest(dict(sorted_set={'a'}), typed_converter_fields, 'sorted_set=a&sorted_set=&sorted_set=a')


def _define_converter_endpoint(converter:Any) -> type[Endpoint]:
  'Define an endpoint with a converter for its single field; definition errors raise.'
  class E(Endpoint):
    converters = {'color': converter}
    class Get:
      color:Color
    def get(self, request:Request, fields:Get) -> Response:
      return Response()
  return E


def _two_params(raw:str, extra:str) -> Color:
  return Color(raw)

def _keyword_only(*, raw:str) -> Color:
  return Color(raw)

def _unannotated(raw): # type: ignore[no-untyped-def] # Intentionally malformed.
  return Color(raw)

async def _async_converter(raw:str) -> Color:
  return Color(raw)

def _callable_input(raw:Callable[[],str]) -> Color:
  return Color(raw())


# Converter definition errors.
_ce = '_define_converter_endpoint.<locals>.E: '
utest_exc(TypeError(_ce + "converter 'color': parameter 'raw' must be annotated with the input type; "
  'define the converter with `def`, since a lambda cannot be annotated.'), _define_converter_endpoint, lambda raw: Color(raw))
utest_exc(TypeError(_ce + "converter 'color': parameter 'raw' must be annotated with the input type; "
  'define the converter with `def`, since a lambda cannot be annotated.'), _define_converter_endpoint, _unannotated)
_one_param_msg = _ce + "converter 'color': must take exactly one positional parameter."
utest_exc(TypeError(_one_param_msg), _define_converter_endpoint, _two_params)
utest_exc(TypeError(_one_param_msg), _define_converter_endpoint, _keyword_only)
utest_exc(TypeError(_ce + "converter 'color': must be a synchronous function, not a coroutine or generator function."),
  _define_converter_endpoint, _async_converter)
utest_exc(TypeError, _define_converter_endpoint, _callable_input)


# No-field endpoint: the inner fields class is optional.

class NoFieldEndpoint(Endpoint):
  def get(self, request:Request, fields:None) -> Response:
    return Response(body='ok' if fields is None else 'fields')


@utest_run
def _() -> None:
  'Endpoint: no fields; the handler receives None.'
  req = _make_request()
  ep = NoFieldEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  response = ep.handle_request(req)
  utest_val(b'ok', response.body)


# prepare_for_request fills fields and handle_request returns the response.

@utest_run
def _() -> None:
  'Endpoint: prepare_for_request with query params.'
  req = _make_request(query=dict(tag='admin'))
  ep = OptionalEndpoint(req, path_params=dict(name='alice'))
  ep.prepare_for_request(req)
  response = ep.handle_request(req)
  utest_val(b'alice,admin', response.body)


# handle_expect_100_continue returns CONTINUE; validation already happened at construction.

@utest_run
def _() -> None:
  'Endpoint: handle_expect_100_continue returns CONTINUE.'
  req = _make_request(query=dict(id='42'))
  ep = IntEndpoint(req, path_params={})
  response = ep.handle_expect_100_continue(req)
  utest_val(HTTPStatus.CONTINUE, response.status)


@utest_run
def _() -> None:
  'Endpoint: construction raises on duplicate path/query params.'
  req = _make_request(query=dict(id='42'))
  utest_exc(ResponseError, IntEndpoint, req, dict(id=5))


@utest_run
def _() -> None:
  'Endpoint: construction raises on excess query params.'
  req = _make_request(query=dict(unknown='x'))
  utest_exc(ResponseError, IntEndpoint, req, dict(id='1'))


# Body-filling endpoint (declares max_body_bytes).

class BodyEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    name:str
    tag:str|None
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.name},{fields.tag}')

class ListEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    tags:list[str]
    counts:list[int]
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.tags},{fields.counts}')
  class Post:
    tags:list[str]
    counts:list[int]
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.tags},{fields.counts}')


@utest_run
def _() -> None:
  'Endpoint: prepare_for_request fills fields from body params.'
  req = _make_request(media_type='application/json', body=b'{"name":"alice","tag":"admin"}')
  ep = BodyEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  response = ep.handle_request(req)
  utest_val(b'alice,admin', response.body)


@utest_run
def _() -> None:
  'Endpoint: prepare_for_request detects duplicate query/body params.'
  req = _make_request(query=dict(tag='query'), media_type='application/json', body=b'{"tag":"body"}')
  ep = BodyEndpoint(req, path_params=dict(name='alice'))
  expect = ep.handle_expect_100_continue(req)
  utest_val(HTTPStatus.CONTINUE, expect.status)
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: prepare_for_request raises on excess body params.'
  req = _make_request(media_type='application/json', body=b'{"name":"alice","extra":"x"}')
  ep = BodyEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: prepare_for_request raises on missing required field with no body.'
  req = _method_request('POST')
  ep = BodyEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


# JSON body with non-string value types.

@utest_run
def _() -> None:
  'Endpoint: prepare_for_request fills int field from JSON body with integer value.'
  req = _make_request(media_type='application/json', body=b'{"id":3}')
  ep = IntEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(3, fields_of(ep).id)


@utest_run
def _() -> None:
  'Endpoint: str field rejects JSON integer value.'
  req = _make_request(media_type='application/json', body=b'{"name":123}')
  ep = BodyEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: prepare_for_request fills list fields from JSON body with array values.'
  req = _make_request(media_type='application/json', body=b'{"tags":["a","b"],"counts":[1,2]}')
  ep = ListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(['a', 'b'], fields_of(ep).tags)
  utest_val([1, 2], fields_of(ep).counts)


@utest_run
def _() -> None:
  'Endpoint: JSON null fills an optional field with None.'
  req = _make_request(media_type='application/json', body=b'{"name":"alice","tag":null}')
  ep = BodyEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(None, fields_of(ep).tag)


@utest_run
def _() -> None:
  'Endpoint: JSON null for a required field raises BadRequestError.'
  req = _make_request(media_type='application/json', body=b'{"id":null}')
  ep = IntEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: a JSON scalar or null for a list field raises BadRequestError; JSON lists must be arrays.'
  for body in (b'{"tags":"a","counts":[1]}', b'{"tags":["a"],"counts":1}', b'{"tags":null,"counts":[1]}',
   b'{"tags":{"0":"a"},"counts":[1]}'):
    req = _make_request(media_type='application/json', body=body)
    ep = ListEndpoint(req, path_params={})
    utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: bool field filled from JSON true value.'
  req = _make_request(media_type='application/json', body=b'{"flag":true}')
  ep = BoolEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(True, fields_of(ep).flag)


@utest_run
def _() -> None:
  'Endpoint: malformed JSON body raises BadRequestError.'
  req = _make_request(media_type='application/json', body=b'{not json')
  ep = BodyEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


# Nested dataclass fields.

@dataclass
class Point:
  x:int
  y:int


class NestedEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    point:Point
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.point}')


class NestedListEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    points:list[Point]
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.points}')


@utest_run
def _() -> None:
  'Endpoint: nested dataclass field filled from JSON body.'
  req = _make_request(media_type='application/json', body=b'{"point":{"x":1,"y":2}}')
  ep = NestedEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Point(1, 2), fields_of(ep).point)


@utest_run
def _() -> None:
  'Endpoint: list[dataclass] field filled from JSON body.'
  req = _make_request(media_type='application/json', body=b'{"points":[{"x":1,"y":2},{"x":3,"y":4}]}')
  ep = NestedListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val([Point(1, 2), Point(3, 4)], fields_of(ep).points)


# List fields.



class OptionalListEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    tags:list[str]|None
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.tags}')
  class Post:
    tags:list[str]|None
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.tags}')


def _urlencoded_request(body:str) -> Request:
  return _make_request(media_type='application/x-www-form-urlencoded', body=body.encode())


def _multipart_request(boundary:str, *parts:bytes) -> Request:
  b = boundary.encode()
  body = b''
  for part in parts:
    body += b'--' + b + b'\r\n' + part + b'\r\n'
  body += b'--' + b + b'--\r\n'
  return _make_request(media_type=f'multipart/form-data; boundary={boundary}', body=body)


def endpoint_body_fields(cls:type[Endpoint], body:str) -> dict[str,Any]:
  'Construct an endpoint with a urlencoded body, prepare it, and return the populated field values.'
  req = _urlencoded_request(body)
  ep = cls(req, path_params={})
  ep.prepare_for_request(req)
  return {k: getattr(ep._fields_obj, k) for k in ep._fields}


@utest_run
def _() -> None:
  'Endpoint: list[str] field filled from urlencoded body with multiple values.'
  result = endpoint_body_fields(ListEndpoint, 'tags=a&tags=b&tags=c&counts=1&counts=2')
  utest_val(['a', 'b', 'c'], result['tags'])
  utest_val([1, 2], result['counts'])


@utest_run
def _() -> None:
  'Endpoint: a multi-value field converter receives the whole list; a single value arrives as a one-element list.'
  utest(dict(tags=['a', 'b']), endpoint_body_fields, ListConverterEndpoint, 'tags=b&tags=a&tags=b')
  utest(dict(tags=['x']), endpoint_body_fields, ListConverterEndpoint, 'tags=x')


@utest_run
def _() -> None:
  'Endpoint: list fields filled from repeated query keys.'
  req = _make_request(query=dict(tags=['a', 'b'], counts=['1', '2']))
  ep = ListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(['a', 'b'], fields_of(ep).tags)
  utest_val([1, 2], fields_of(ep).counts)


@utest_run
def _() -> None:
  'Endpoint: a single query value fills a list field as a one-element list.'
  req = _make_request(query=dict(tags='a', counts='1'))
  ep = ListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(['a'], fields_of(ep).tags)
  utest_val([1], fields_of(ep).counts)


@utest_run
def _() -> None:
  'Endpoint: a repeated query key for a non-list field raises BadRequestError.'
  utest_exc(ResponseError, IntEndpoint, _make_request(query=dict(id=['1', '2'])), {})


class LooseEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    any_val:Any|None
    obj_val:object|None
    union_val:str|list[str]|None
  def post(self, request:Request, fields:Post) -> Response:
    return Response()


@utest_run
def _() -> None:
  'Endpoint: a repeated key is rejected for every non-list field, including Any, object and unions with a list member.'
  for name in ('any_val', 'obj_val', 'union_val'):
    utest_exc(ResponseError, endpoint_body_fields, LooseEndpoint, f'{name}=a&{name}=b')
    utest_exc(ResponseError, LooseEndpoint, _make_request(query={name: ['a', 'b']}), {})
  utest(dict(any_val='a', obj_val='b', union_val='c'), endpoint_body_fields, LooseEndpoint, 'any_val=a&obj_val=b&union_val=c')


@utest_run
def _() -> None:
  'Endpoint: a repeated multipart key is rejected for a non-list field.'
  part = b'Content-Disposition: form-data; name="any_val"\r\n\r\na'
  req = _multipart_request('boundary', part, part)
  ep = LooseEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: a JSON array is a single value for an Any field.'
  req = _make_request(media_type='application/json', body=b'{"any_val":["a","b"]}')
  ep = LooseEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(['a', 'b'], fields_of(ep).any_val)


@utest_run
def _() -> None:
  'Endpoint: list[str]|None field with values present.'
  result = endpoint_body_fields(OptionalListEndpoint, 'tags=x&tags=y')
  utest_val(['x', 'y'], result['tags'])


@utest_run
def _() -> None:
  'Endpoint: list[str]|None field absent from body is None.'
  result = endpoint_body_fields(OptionalListEndpoint, '')
  utest_val(None, result['tags'])


@utest_run
def _() -> None:
  'Endpoint: JSON null for an optional list field is None; the null is not wrapped into a list.'
  req = _make_request(media_type='application/json', body=b'{"tags":null}')
  ep = OptionalListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(None, fields_of(ep).tags)


@utest_run
def _() -> None:
  'Endpoint: a single NUL fills a list field as the empty list, as pithy.js sends for an unchecked checkbox set.'
  utest(dict(tags=[], counts=[]), endpoint_body_fields, ListEndpoint, 'tags=%00&counts=%00')
  utest(dict(tags=[]), endpoint_body_fields, OptionalListEndpoint, 'tags=%00')
  utest(dict(tags=[]), endpoint_body_fields, ListConverterEndpoint, 'tags=%00')
  req = _make_request(query=dict(tags='\x00', counts='\x00'))
  ep = ListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val([], fields_of(ep).tags)
  utest_val([], fields_of(ep).counts)


@utest_run
def _() -> None:
  'Endpoint: empty strings remain list elements, including a single empty string.'
  utest(dict(tags=['']), endpoint_body_fields, OptionalListEndpoint, 'tags=')
  utest(dict(tags=['a', '']), endpoint_body_fields, OptionalListEndpoint, 'tags=a&tags=')


@utest_run
def _() -> None:
  'Endpoint: NUL mixed with other form or query values is rejected, including repeated markers.'
  for body in ('tags=%00&tags=a', 'tags=a&tags=%00', 'tags=%00&tags=%00', 'tags=%00&tags='):
    utest_exc(ResponseError, endpoint_body_fields, OptionalListEndpoint, body)
  utest_exc(ResponseError, OptionalListEndpoint, _make_request(query=dict(tags=['\x00', 'a'])), {})


@utest_run
def _() -> None:
  'Endpoint: multipart text fields support the NUL marker and reject it mixed with other values.'
  marker = b'Content-Disposition: form-data; name="tags"\r\n\r\n\x00'
  value = b'Content-Disposition: form-data; name="tags"\r\n\r\na'
  req = _multipart_request('boundary', marker)
  ep = OptionalListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val([], fields_of(ep).tags)
  req = _multipart_request('boundary', marker, value)
  ep = OptionalListEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: JSON values do not interpret NUL as an empty-list marker.'
  for body, expected in (
    (b'{"tags":[]}', []),
    (b'{"tags":[""]}', ['']),
    (b'{"tags":["\\u0000"]}', ['\x00']),
    (b'{"tags":["\\u0000","a"]}', ['\x00', 'a']),
  ):
    req = _make_request(media_type='application/json', body=body)
    ep = OptionalListEndpoint(req, path_params={})
    ep.prepare_for_request(req)
    utest_val(expected, fields_of(ep).tags)


@utest_run
def _() -> None:
  'Endpoint: a path param for a multi-value field is a developer error; the Router rejects the route at registration.'
  utest_exc(TypeError, OptionalListEndpoint, _make_request(), dict(tags='a'))
  utest_exc(TypeError("Route '/{tags}': OptionalListEndpoint.Get.tags: a path param cannot fill a multi-value field."),
    Router, {'/{tags}': OptionalListEndpoint}, default_public=True)


class RouteParamEndpoint(Endpoint):
  class Get:
    uid:int
  def get(self, request:Request, fields:Get) -> Response:
    return Response()
  def delete(self, request:Request, fields:None) -> Response:
    return Response()


class RouteParamPartialEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    uid:int
  def get(self, request:Request, fields:Get) -> Response:
    return Response()
  class Post:
    name:str
  def post(self, request:Request, fields:Post) -> Response:
    return Response()


@utest_run
def _() -> None:
  'Router: every fields class of an endpoint must declare each route param.'
  utest_exc(TypeError("Route '/users/{uid:int}': RouteParamPartialEndpoint: route param 'uid' is not a field: "
    'RouteParamPartialEndpoint.Post does not declare it.'),
    Router, {'/users/{uid:int}': RouteParamPartialEndpoint}, default_public=True)
  utest_exc(TypeError(
    "Route '/users/{uid:int}': RouteParamEndpoint: route param 'uid' is not a field: delete has no fields class."),
    Router, {'/users/{uid:int}': RouteParamEndpoint}, default_public=True)
  # Fixed routes, and routes whose params every fields class declares, are accepted.
  Router({'/users': RouteParamPartialEndpoint, '/users/{id:int}': IntEndpoint}, default_public=True)


@utest_run
def _() -> None:
  'Router: a function route must declare each route param as a parameter.'
  def item(request:Request, q:str) -> Response:
    return Response()
  qn = item.__qualname__
  utest_exc(TypeError(
    f"Route '/items/{{item_id:int}}': {qn}: route param 'item_id' is not a field: {qn}.Get does not declare it."),
    Router, {'/items/{item_id:int}': item}, default_public=True)


@utest_run
def _() -> None:
  'Endpoint: list[str] required but not submitted raises BadRequestError.'
  req = _urlencoded_request('')
  ep = ListEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: list field same name from query and body raises BadRequestError.'
  req = _make_request(query=dict(tags='a'), media_type='application/x-www-form-urlencoded', body=b'tags=b&counts=1')
  ep = ListEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: scalar field receiving multiple values raises BadRequestError.'
  req = _urlencoded_request('name=a&name=b')
  ep = BodyEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


# UploadedFile fields.

class UploadedFileEndpoint(Endpoint):
  max_body_bytes = 4096
  class Post:
    file:UploadedFile
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.file.filename}')


@utest_run
def _() -> None:
  'Endpoint: UploadedFile field filled from multipart body.'
  part = b'Content-Disposition: form-data; name="file"; filename="hello.txt"\r\nContent-Type: application/octet-stream\r\n\r\nhello'
  req = _multipart_request('boundary123', part)
  ep = UploadedFileEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val('hello.txt', fields_of(ep).file.filename)
  utest_val(b'hello', fields_of(ep).file.data)


@utest_run
def _() -> None:
  'Endpoint: UploadedFile field raises BadRequestError when given a string value.'
  req = _urlencoded_request('file=not-a-file')
  ep = UploadedFileEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: UploadedFile field rejects a JSON dict with matching keys (prefigure guard).'
  body = b'{"file":{"field_name":"file","filename":"x.txt","data":"hi","content_type":"text/plain"}}'
  req = _make_request(media_type='application/json', body=body)
  ep = UploadedFileEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


class MultiFileEndpoint(Endpoint):
  max_body_bytes = 8192
  class Post:
    files:list[UploadedFile]
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.files}')


@utest_run
def _() -> None:
  'Endpoint: list[UploadedFile] field filled from multiple multipart file parts.'
  part_a = b'Content-Disposition: form-data; name="files"; filename="a.txt"\r\nContent-Type: text/plain\r\n\r\nAAA'
  part_b = b'Content-Disposition: form-data; name="files"; filename="b.txt"\r\nContent-Type: text/plain\r\n\r\nBBB'
  req = _multipart_request('boundary123', part_a, part_b)
  ep = MultiFileEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(['a.txt', 'b.txt'], [f.filename for f in fields_of(ep).files])
  utest_val([b'AAA', b'BBB'], [f.data for f in fields_of(ep).files])


class MixedMultipartEndpoint(Endpoint):
  max_body_bytes = 8192
  class Post:
    note:str
    file:UploadedFile
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.note}:{fields.file.filename}')


@utest_run
def _() -> None:
  'Endpoint: multipart body fills both text and file fields.'
  text_part = b'Content-Disposition: form-data; name="note"\r\n\r\nhello'
  file_part = b'Content-Disposition: form-data; name="file"; filename="f.bin"\r\nContent-Type: application/octet-stream\r\n\r\n\x00\x01'
  req = _multipart_request('boundary123', text_part, file_part)
  ep = MixedMultipartEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val('hello', fields_of(ep).note)
  utest_val('f.bin', fields_of(ep).file.filename)
  utest_val(b'\x00\x01', fields_of(ep).file.data)


# body_field mode: the whole parsed body fills a single named field.

class ListBodyFieldEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'payload'
  class Post:
    payload:list[int]
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.payload}')


class IntBodyFieldEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'payload'
  class Post:
    payload:int
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.payload}')


class PointBodyFieldEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'payload'
  class Post:
    payload:Point
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.payload}')


@utest_run
def _() -> None:
  'Endpoint: body_field fills a list field from a JSON array body.'
  req = _make_request(media_type='application/json', body=b'[1,2,3]')
  ep = ListBodyFieldEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val([1, 2, 3], fields_of(ep).payload)


@utest_run
def _() -> None:
  'Endpoint: a list body_field rejects a JSON scalar body and a whole form body, rather than wrapping them in a list.'
  for req in (_make_request(media_type='application/json', body=b'1'), _urlencoded_request('a=1')):
    ep = ListBodyFieldEndpoint(req, path_params={})
    utest_exc(ResponseError, ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: body_field fills a scalar field from a JSON scalar body.'
  req = _make_request(media_type='application/json', body=b'42')
  ep = IntBodyFieldEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(42, fields_of(ep).payload)


@utest_run
def _() -> None:
  'Endpoint: body_field fills a dataclass field from a JSON object body.'
  req = _make_request(media_type='application/json', body=b'{"x":1,"y":2}')
  ep = PointBodyFieldEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Point(1, 2), fields_of(ep).payload)


@utest_run
def _() -> None:
  'Endpoint: body_field fills a dataclass field from a urlencoded body.'
  req = _urlencoded_request('x=1&y=2')
  ep = PointBodyFieldEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Point(1, 2), fields_of(ep).payload)


class MixedBodyFieldEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'payload'
  class Post:
    payload:Point
    label:str
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.label}:{fields.payload}')


@utest_run
def _() -> None:
  'Endpoint: body_field endpoint still fills other fields from query params.'
  req = _make_request(query=dict(label='a'), media_type='application/json', body=b'{"x":1,"y":2}')
  ep = MixedBodyFieldEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val('a', fields_of(ep).label)
  utest_val(Point(1, 2), fields_of(ep).payload)


@utest_run
def _() -> None:
  'Endpoint: query param sharing the body_field name raises duplicate error at prepare_for_request.'
  req = _make_request(query=dict(payload='1'), media_type='application/json', body=b'2')
  ep = IntBodyFieldEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


def _make_bad_body_field_endpoint() -> type[Endpoint]:
  class BadBodyFieldEndpoint(Endpoint):
    body_field = 'payload'
    class Get:
      other:int
    def get(self, request:Request, fields:Get) -> Response:
      return Response(body='')
  return BadBodyFieldEndpoint


# Class definition raises when body_field does not name a declared field.
utest_exc(TypeError, _make_bad_body_field_endpoint)


# body_field with an annotation-only payload class: transtruct instantiates it bare and sets attributes directly.

class BarePayload:
  x:int
  y:int
  note:str = 'default'


class BarePayloadEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'payload'
  class Post:
    payload:BarePayload
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.payload}')


@utest_run
def _() -> None:
  'Endpoint: body_field fills an annotation-only payload class from a JSON object body.'
  req = _make_request(media_type='application/json', body=b'{"x":1,"y":2}')
  ep = BarePayloadEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(1, fields_of(ep).payload.x)
  utest_val(2, fields_of(ep).payload.y)
  utest_val('default', fields_of(ep).payload.note)


@utest_run
def _() -> None:
  'Endpoint: annotation-only payload missing a required key raises BadRequestError.'
  req = _make_request(media_type='application/json', body=b'{"x":1}')
  ep = BarePayloadEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


# remaining_field: a `dict[str,V]` field collects every undeclared query and body param.

class RemainingEndpoint(Endpoint):
  max_body_bytes = 1024
  remaining_field = 'extras'
  class Get:
    q:str
    extras:dict[str,int]
  def get(self, request:Request, fields:Get) -> Response:
    return Response()
  class Post:
    q:str
    extras:dict[str,list[str]]
  def post(self, request:Request, fields:Post) -> Response:
    return Response()
  class Delete:
    q:str
  def delete(self, request:Request, fields:Delete) -> Response:
    return Response()


class RemainingAnyEndpoint(Endpoint):
  max_body_bytes = 1024
  remaining_field = 'extras'
  class Post:
    extras:dict[str,Any]
  def post(self, request:Request, fields:Post) -> Response:
    return Response()


class RemainingOptEndpoint(Endpoint):
  remaining_field = 'extras'
  class Get:
    extras:dict[str,int|None]
  def get(self, request:Request, fields:Get) -> Response:
    return Response()


def remaining_fields(cls:type[Endpoint], req:Request, path_params:dict[str,str]|None=None) -> Any:
  'Construct and prepare an endpoint, then return its remaining field value.'
  ep = cls(req, path_params=path_params or {})
  ep.prepare_for_request(req)
  return fields_of(ep).extras


@utest_run
def _() -> None:
  'Endpoint: the remaining field collects undeclared query params converted to its value type.'
  utest(dict(year=2020, page=3), remaining_fields, RemainingEndpoint, _make_request(query=dict(q='x', year='2020', page='3')))
  utest({}, remaining_fields, RemainingEndpoint, _make_request(query=dict(q='x')))
  # The remaining field name is not a parameter name; a param of that name is collected.
  utest(dict(extras=1), remaining_fields, RemainingEndpoint, _make_request(query=dict(q='x', extras='1')))


@utest_run
def _() -> None:
  'Endpoint: remaining entries follow the field rules of the value type.'
  utest_exc(ResponseError, remaining_fields, RemainingEndpoint, _make_request(query=dict(q='x', year='abc')))
  utest_exc(ResponseError, remaining_fields, RemainingEndpoint, _make_request(query=dict(q='x', year=['1', '2'])))
  utest(dict(a=None, b=1), remaining_fields, RemainingOptEndpoint, _make_request(query=dict(a='', b='1')))


@utest_run
def _() -> None:
  'Endpoint: a dict[str,list[str]] remaining field collects repeated keys, single values and the NUL marker.'
  utest(dict(a=['1', '2'], b=['x'], c=[]), remaining_fields, RemainingEndpoint, _urlencoded_request('q=x&a=1&a=2&b=x&c=%00'))
  utest(dict(a=['1'], b=['2']), remaining_fields, RemainingEndpoint,
    _make_request(query=dict(a='1'), media_type='application/x-www-form-urlencoded', body=b'q=x&b=2'))


@utest_run
def _() -> None:
  'Endpoint: remaining entries from JSON are converted as submitted.'
  req = _make_request(media_type='application/json', body=b'{"q":"x","a":["1","2"]}')
  utest(dict(a=['1', '2']), remaining_fields, RemainingEndpoint, req)
  req = _make_request(media_type='application/json', body=b'{"q":"x","a":"1"}')
  utest_exc(ResponseError, remaining_fields, RemainingEndpoint, req)
  req = _make_request(media_type='application/json', body=b'{"a":[1,"x"],"b":{"c":null}}')
  utest(dict(a=[1, 'x'], b=dict(c=None)), remaining_fields, RemainingAnyEndpoint, req)
  utest_exc(ResponseError, remaining_fields, RemainingAnyEndpoint, _urlencoded_request('a=1&a=2'))


@utest_run
def _() -> None:
  'Endpoint: remaining entries reject duplicates across sources; path params and other methods are not collected.'
  req = _make_request(query=dict(a='1'), media_type='application/x-www-form-urlencoded', body=b'q=x&a=2')
  utest_exc(ResponseError, remaining_fields, RemainingEndpoint, req)
  utest_exc(ResponseError, RemainingEndpoint, _make_request(query=dict(q='x')), dict(a='1'))
  utest_exc(ResponseError, RemainingEndpoint, _method_request('DELETE', query=dict(q='x', a='1')), {})


@utest_run
def _() -> None:
  'Endpoint: the expect_100_continue hook sees remaining entries from the query.'
  req = _make_request(query=dict(a='1'), media_type='application/x-www-form-urlencoded', body=b'q=x')
  ep = RemainingEndpoint(req, path_params={})
  utest_val(dict(a=['1']), fields_of(ep).extras)


class RemainingSetEndpoint(Endpoint):
  remaining_field = 'extras'
  class Get:
    extras:dict[str,set[int]]
  def get(self, request:Request, fields:Get) -> Response:
    return Response()


@utest_run
def _() -> None:
  'Endpoint: a remaining field with a set value type collects each key as a set.'
  req = _make_request(query=dict(a=['1', '2', '1'], b='3'))
  utest(dict(a={1, 2}, b={3}), remaining_fields, RemainingSetEndpoint, req)


def _define_remaining_endpoint(remaining_type:Any, **attrs:Any) -> type[Endpoint]:
  'Define a remaining-field endpoint class with the given field type and class attributes; definition errors raise.'
  Post = type('Post', (), {'__annotations__': {'extras': remaining_type}})
  def post(self:Endpoint, request:Request, fields:Any) -> Response:
    return Response()
  post.__annotations__['fields'] = Post
  return type('E', (Endpoint,), {'remaining_field': 'extras', 'Post': Post, 'post': post, **attrs})


# Remaining field definition errors.
utest_exc(TypeError, _define_remaining_endpoint, dict[str,int]|None)
utest_exc(TypeError, _define_remaining_endpoint, dict[int,int])
utest_exc(TypeError, _define_remaining_endpoint, list[str])
utest_exc(TypeError, _define_remaining_endpoint, dict[str,Callable[[int],int]])
utest_exc(TypeError, _define_remaining_endpoint, dict[str,int], body_field='extras')
utest_exc(TypeError, _define_remaining_endpoint, dict[str,int], converters=dict(extras=int))
utest_exc(TypeError, _define_remaining_endpoint, dict[str,int], remaining_field='missing')


# body_field with a custom Transtructor: a selector chooses a concrete subtype from the top-level body.
# This is the motivating case for body_field: custom interpretation of the whole body as one object.

@dataclass
class Shape:
  kind:str


@dataclass
class Circle(Shape):
  radius:int


@dataclass
class Rect(Shape):
  w:int
  h:int


shape_transtructor = Transtructor(strict=False, sensitive=True)

@shape_transtructor.selector(Shape)
def _select_shape(static_type:TypeForm[Any], val:Any, ctx:Any) -> TypeForm[Any]:
  match val:
    case {'kind': 'circle'}: return Circle
    case {'kind': 'rect'}: return Rect
    case _: return static_type


def _transtruct_shape(raw:Any) -> Shape:
  return shape_transtructor.transtruct(Shape, raw)


class ShapeBodyEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'shape'
  converters = {'shape': _transtruct_shape}
  class Post:
    shape:Shape
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.shape}')


@utest_run
def _() -> None:
  'Endpoint: body_field with a selector Transtructor constructs the concrete subtype.'
  req = _make_request(media_type='application/json', body=b'{"kind":"circle","radius":3}')
  ep = ShapeBodyEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Circle(kind='circle', radius=3), fields_of(ep).shape)


@utest_run
def _() -> None:
  'Endpoint: body_field with a selector Transtructor constructs an alternate subtype.'
  req = _make_request(media_type='application/json', body=b'{"kind":"rect","w":2,"h":3}')
  ep = ShapeBodyEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Rect(kind='rect', w=2, h=3), fields_of(ep).shape)


# Per-class transtructor customization via the prefigure/selector classmethod decorators.

class PrefiguredPointEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    point:Point
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.point}')


@PrefiguredPointEndpoint.prefigure(Point)
def _prefigure_point(cls:TypeForm[Any], val:Any, ctx:Any) -> Any:
  if isinstance(val, str):
    x, _, y = val.partition(',')
    return {'x': x, 'y': y}
  return val


@utest_run
def _() -> None:
  'Endpoint: per-class prefigure reshapes a string into a Point.'
  req = _make_request(media_type='application/json', body=b'{"point":"3,4"}')
  ep = PrefiguredPointEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Point(3, 4), fields_of(ep).point)


@utest_run
def _() -> None:
  'Endpoint: per-class prefigure does not affect other endpoints using the same type.'
  req = _make_request(media_type='application/json', body=b'{"point":"3,4"}')
  ep = NestedEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


class ShapeSelectorEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'shape'
  class Post:
    shape:Shape
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.shape}')


@ShapeSelectorEndpoint.selector(Shape)
def _select_shape_for_endpoint(static_type:TypeForm[Any], val:Any, ctx:Any) -> TypeForm[Any]:
  match val:
    case {'kind': 'circle'}: return Circle
    case {'kind': 'rect'}: return Rect
    case _: return static_type


@utest_run
def _() -> None:
  'Endpoint: per-class selector constructs the concrete subtype from the body.'
  req = _make_request(media_type='application/json', body=b'{"kind":"rect","w":4,"h":5}')
  ep = ShapeSelectorEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Rect(kind='rect', w=4, h=5), fields_of(ep).shape)


# Literal and alias field types: the field holds the precise type, so handlers need no cast.

type Order = Literal['asc','desc']


class LiteralEndpoint(Endpoint):
  class Get:
    order:Order
    rank:Literal[1,2]
    tag:Literal['a','b']|None
    counts:Annotated[list[int],'meta']
  def get(self, request:Request, fields:Get) -> Response:
    order:Order = fields.order # Statically precise; no cast required.
    return Response(body=f'{order},{fields.rank},{fields.tag},{fields.counts}')


utest(dict(order='asc', rank=1, tag='a', counts=[3]), endpoint_fields, LiteralEndpoint,
  order='asc', rank='1', tag='a', counts='3') # Note: rank is coerced from the raw string to the int literal member.
utest(dict(order='desc', rank=2, tag=None, counts=[3]), endpoint_fields, LiteralEndpoint,
  order='desc', rank='2', counts='3')

utest_exc(ResponseError, endpoint_fields, LiteralEndpoint, order='sideways', rank='1', counts='3') # Not a literal member.
utest_exc(ResponseError, endpoint_fields, LiteralEndpoint, order='asc', rank='3', counts='3')
utest_exc(ResponseError, endpoint_fields, LiteralEndpoint, order='asc', rank='1', tag='c', counts='3')


class LiteralListEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    kinds:list[Literal['a','b']]
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.kinds}')


@utest_run
def _() -> None:
  'Endpoint: list of literals filled from a urlencoded body with multiple values.'
  body = urlencode([('kinds','a'), ('kinds','b')]).encode()
  req = _make_request(media_type='application/x-www-form-urlencoded', body=body)
  ep = LiteralListEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(['a', 'b'], fields_of(ep).kinds)


@utest_run
def _() -> None:
  'Endpoint: an invalid literal element of a list field raises BadRequestError.'
  body = urlencode([('kinds','a'), ('kinds','c')]).encode()
  req = _make_request(media_type='application/x-www-form-urlencoded', body=body)
  ep = LiteralListEndpoint(req, path_params={})
  utest_exc(ResponseError, ep.prepare_for_request, req)


# A union field with more than one non-primitive member is filled via a selector registered for the union.

class ShapeUnionEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'shape'
  class Post:
    shape:Circle|Rect
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.shape}')


@ShapeUnionEndpoint.selector(Circle|Rect)
def _select_shape_union(static_type:TypeForm[Any], val:Any, ctx:Any) -> TypeForm[Any]:
  match val:
    case {'kind': 'circle'}: return Circle
    case {'kind': 'rect'}: return Rect
    case _: return static_type


@utest_run
def _() -> None:
  'Endpoint: a union field selects the concrete member type from the body.'
  req = _make_request(media_type='application/json', body=b'{"kind":"circle","radius":7}')
  ep = ShapeUnionEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(Circle(kind='circle', radius=7), fields_of(ep).shape)


# A union of primitive members passes a matching raw value through unconverted.
# Since path, query and form values are always str, `int|str` yields the str,
# and `int|float` rejects every str unless a selector chooses the member type to convert to.

class IntStrUnionEndpoint(Endpoint):
  class Get:
    val:int|str
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.val}')


class IntFloatUnionEndpoint(Endpoint):
  class Get:
    val:int|float
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.val}')


utest(dict(val='1'), endpoint_fields, IntStrUnionEndpoint, val='1') # The raw str matches the str member; no int conversion.
utest_exc(ResponseError, endpoint_fields, IntFloatUnionEndpoint, val='1') # A str matches no member of `int|float`.


class SelectedNumUnionEndpoint(Endpoint):
  class Get:
    val:int|float
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.val}')


@SelectedNumUnionEndpoint.selector(int|float)
def _select_num(static_type:TypeForm[Any], val:Any, ctx:Any) -> TypeForm[Any]:
  return float if (isinstance(val, str) and '.' in val) else int


utest(dict(val=1), endpoint_fields, SelectedNumUnionEndpoint, val='1')
utest(dict(val=2.5), endpoint_fields, SelectedNumUnionEndpoint, val='2.5')


# Field types that no converter can be built for are developer errors, reported when converters are resolved.

class UnselectedShapeEndpoint(Endpoint):
  max_body_bytes = 1024
  body_field = 'shape'
  class Post:
    shape:Circle|Rect
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.shape}')


# The Router resolves converters for every registered endpoint, so this fails at startup rather than on first request.
utest_exc(TypeError, Router, {'/shape': UnselectedShapeEndpoint})
utest_exc(TypeError, UnselectedShapeEndpoint, _make_request(), {}) # The same error if the class is used directly.


@utest_run
def _() -> None:
  'Router: constructing a router resolves the converters of every registered endpoint.'
  class RouterResolvedEndpoint(Endpoint):
    class Get:
      n:int
    def get(self, request:Request, fields:Get) -> Response:
      return Response(body=f'{fields.n}')
  utest_val(False, RouterResolvedEndpoint._converters_resolved)
  Router({'/n': RouterResolvedEndpoint}, default_public=True)
  utest_val(True, RouterResolvedEndpoint._converters_resolved)


# Callable field types are rejected at class definition: the transtructor would pass the raw value through unconverted.

def _make_callable_field_endpoint() -> type[Endpoint]:
  class CallableFieldEndpoint(Endpoint):
    class Get:
      fn:Callable[[int],int]
    def get(self, request:Request, fields:Get) -> Response:
      return Response(body='')
  return CallableFieldEndpoint

utest_exc(TypeError, _make_callable_field_endpoint)


# Customization is mediated: not on Endpoint itself, and not after a class's field converters are resolved.

utest_exc(TypeError, Endpoint.prefigure, Point)
utest_exc(TypeError, Endpoint.selector, Point)


class LateCustomizationEndpoint(Endpoint):
  class Get:
    n:int
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.n}')


@utest_run
def _() -> None:
  'Endpoint: customizing after the class has handled a request raises TypeError.'
  req = _make_request(query=dict(n='1'))
  ep = LateCustomizationEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val(1, fields_of(ep).n)
  utest_exc(TypeError, LateCustomizationEndpoint.prefigure, Point)


# Accepted methods are derived from the handler methods defined; HEAD accompanies GET.

class PostEndpoint(Endpoint):
  max_body_bytes = 1024
  class Post:
    name:str
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=fields.name)


class MultiMethodEndpoint(Endpoint):
  'A GET and POST handler sharing a route declare separate schemas.'
  max_body_bytes = 1024
  class Get:
    tag:str|None
  class Post:
    name:str
    tag:str|None
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'get:{fields.tag}')
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'post:{fields.name},{fields.tag}')


utest(frozenset({'POST'}), lambda: PostEndpoint._methods)
utest(frozenset({'GET', 'HEAD', 'POST'}), lambda: MultiMethodEndpoint._methods)
utest(frozenset({'GET', 'HEAD'}), lambda: DateEndpoint._methods)


def dispatch(cls:type[Endpoint], req:Request) -> object:
  ep = cls(req, path_params={})
  ep.prepare_for_request(req)
  return ep.handle_request(req).body


@utest_run
def _() -> None:
  'Endpoint: each method fills its own fields class and dispatches to its handler.'
  utest(b'get:None', dispatch, MultiMethodEndpoint, _method_request('GET'))
  utest(b'get:x', dispatch, MultiMethodEndpoint, _method_request('GET', dict(tag='x')))
  utest(b'post:alice,None', dispatch, MultiMethodEndpoint,
    _method_request('POST', media_type='application/json', body=b'{"name":"alice"}'))
  # `name` is required by Post but unknown to Get.
  utest_exc(ResponseError, dispatch, MultiMethodEndpoint, _method_request('POST', media_type='application/json', body=b'{}'))
  utest_exc(ResponseError, dispatch, MultiMethodEndpoint, _method_request('GET', dict(name='alice')))


class DeleteEndpoint(Endpoint):
  class Delete:
    id:int
  def delete(self, request:Request, fields:Delete) -> Response:
    return Response(body='deleted')


@utest_run
def _() -> None:
  'Endpoint: a body on GET, HEAD or DELETE is rejected at construction, whether declared by length, encoding or media type.'
  body = b'{"tag":"x"}'
  for method in ('GET', 'HEAD'):
    utest_exc(ResponseError, MultiMethodEndpoint, _method_request(method, media_type='application/json', body=body), {})
    req = replace(_method_request(method), content_length=3)
    utest_exc(ResponseError, MultiMethodEndpoint, req, {})
    req = replace(_method_request(method), headers={'transfer-encoding': 'chunked'})
    utest_exc(ResponseError, MultiMethodEndpoint, req, {})
  utest_exc(ResponseError, DeleteEndpoint, _method_request('DELETE', media_type='application/json', body=body), {})
  utest(b'deleted', dispatch, DeleteEndpoint, _method_request('DELETE', dict(id='1')))


def _make_bodiless_max_body_endpoint() -> type[Endpoint]:
  class BodilessMaxBodyEndpoint(Endpoint):
    max_body_bytes = 1024 # Meaningless without a body method handler.
    def get(self, request:Request, fields:None) -> Response:
      return Response()
  return BodilessMaxBodyEndpoint

utest_exc(TypeError, _make_bodiless_max_body_endpoint)


@utest_run
def _() -> None:
  'Endpoint: HEAD dispatches to get; other unhandled methods raise MethodNotAllowedError at construction.'
  utest(b'get:x', dispatch, MultiMethodEndpoint, _method_request('HEAD', dict(tag='x')))
  utest_exc(MethodNotAllowedError, PostEndpoint, _method_request('GET'), {})
  utest_exc(MethodNotAllowedError, PostEndpoint, _method_request('HEAD'), {})
  utest_exc(MethodNotAllowedError, MultiMethodEndpoint, _method_request('DELETE'), {})


# Router raises MethodNotAllowedError when the request method is not in the endpoint's _methods.

utest_exc(MethodNotAllowedError, Router({'/' : PostEndpoint}, default_public=True).resolve_route, _make_request()) # GET vs POST-only.


@utest_run
def _() -> None:
  'Router: MethodNotAllowedError includes Allow header, listing HEAD alongside GET.'
  for cls, method, allow in ((PostEndpoint, 'GET', 'POST'), (DateEndpoint, 'POST', 'GET, HEAD')):
    try:
      Router({'/' : cls}, default_public=True).resolve_route(_method_request(method))
    except MethodNotAllowedError as exc:
      assert exc.headers is not None
      utest(allow, exc.headers.get, 'allow')
    else:
      raise AssertionError('expected MethodNotAllowedError')


@utest_run
def _() -> None:
  'Router: a HEAD request resolves to an endpoint that defines get.'
  req = _method_request('HEAD', dict(id='7'))
  handler = Router({'/' : IntEndpoint}, default_public=True).resolve_route(req).get_handler(req)
  utest_val(b'7', handler.handle_request(req).body)


# Body size validation at construction (the content_length head check).

def _make_body_request(*, content_length:int|None, headers:dict[str,str]|None=None) -> Request:
  return Request(method='POST', scheme='http', host='localhost', port=80, raw_path='/', query_str='name=a',
    headers=headers or {}, client_addr=('127.0.0.1', 0), content_length=content_length, conn=None)


@utest_run
def _() -> None:
  'Endpoint construction rejects a declared body larger than max_body_bytes.'
  # PostEndpoint.max_body_bytes is 1024.
  utest_exc(BodyTooLargeError, PostEndpoint, _make_body_request(content_length=2000), {})


@utest_run
def _() -> None:
  'Endpoint construction allows a declared body within max_body_bytes.'
  endpoint = PostEndpoint(_make_body_request(content_length=10), {})
  utest_val('a', fields_of(endpoint).name)


@utest_run
def _() -> None:
  'Endpoint construction allows a body with no declared length (content_length None, e.g. chunked); the size cap is'
  ' enforced later while reading.'
  endpoint = PostEndpoint(_make_body_request(content_length=None, headers={'transfer-encoding': 'chunked'}), {})
  utest_val('a', fields_of(endpoint).name)


# Blank values: string sources transtruct the empty string to None for optional types; JSON does not.

class BlankEndpoint(Endpoint):
  max_body_bytes = 1024
  class Get:
    start:datetime|None
    count:int|None
    tag:str|None
    name:str
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body='')
  class Post:
    start:datetime|None
    count:int|None
    tag:str|None
    name:str
    counts:list[int|None]|None
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body='')


class RequiredBlankEndpoint(Endpoint):
  class Get:
    start:datetime
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body='')


@utest_run
def _() -> None:
  'Endpoint: a blank query value is None for optional fields, except where str accepts the empty string as it is.'
  req = _make_request(query=dict(start='', count='', tag='', name=''))
  ep = BlankEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  f = fields_of(ep)
  utest_val((None, None, '', ''), (f.start, f.count, f.tag, f.name))


@utest_run
def _() -> None:
  'Endpoint: nonblank query values for optional fields convert as usual.'
  req = _make_request(query=dict(start='2026-03-14T12:00', count='2', tag='t', name='n'))
  ep = BlankEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  f = fields_of(ep)
  utest_val((datetime(2026, 3, 14, 12, 0), 2, 't', 'n'), (f.start, f.count, f.tag, f.name))


# Blank urlencoded body values, including elements of a list of optionals.
utest(dict(start=None, count=None, tag='', name='', counts=[1, None]),
  endpoint_body_fields, BlankEndpoint, 'start=&count=&tag=&name=&counts=1&counts=')

# A blank value for a required field is still rejected.
utest_exc(ResponseError, RequiredBlankEndpoint, _make_request(query=dict(start='')), {})


@utest_run
def _() -> None:
  'Endpoint: JSON can represent null, so an empty string is not converted to None.'
  req = _make_request(media_type='application/json', body=b'{"name":"n","tag":""}')
  ep = BlankEndpoint(req, path_params={})
  ep.prepare_for_request(req)
  utest_val('', fields_of(ep).tag)
  for body in (b'{"name":"n","start":""}', b'{"name":"n","count":""}', b'{"name":"n","counts":[1,""]}'):
    req = _make_request(media_type='application/json', body=body)
    utest_exc(ResponseError, BlankEndpoint(req, path_params={}).prepare_for_request, req)


@utest_run
def _() -> None:
  'Function GET routes receive path and query fields as arguments, with None for absent optional fields.'
  def item(request:Request, item_id:int, *, tags:list[int], note:str|None) -> Response:
    return Response(body=f'{request.method}:{item_id}:{tags}:{note!r}')

  router = Router({'/items/{item_id:int}': get_endpoint(item)}, default_public=True)

  def respond(query:dict[str,str|int|list[str]], method:str='GET') -> bytes:
    req = replace(_method_request(method, query), raw_path='/items/7')
    handler = router.resolve_route(req).get_handler(req)
    handler.prepare_for_request(req)
    body = handler.handle_request(req).body
    assert isinstance(body, bytes)
    return body

  utest(b"GET:7:[2, 3]:'hi'", respond, dict(tags=['2', '3'], note='hi'))
  utest(b'GET:7:[4]:None', respond, dict(tags='4'))
  utest(b'HEAD:7:[4]:None', respond, dict(tags='4'), 'HEAD')
  utest_exc(BadRequestError, respond, dict(tags='2', extra='x'))
  utest_exc(MethodNotAllowedError, respond, dict(tags='2'), 'POST') # Only the GET spec is generated.


@utest_run
def _() -> None:
  'Functions can have no fields, field names that collide with handler method parameters, and Response subclass returns.'
  class Page(Response): pass

  def home(request:Request) -> Page:
    return Page(body='home')

  def named(request:Request, fields:int, self:str, *, _value:Literal['a','b']) -> Response:
    return Response(body=f'{fields}:{self}:{_value}')

  cases:list[tuple[Callable[...,Response],dict[str,str|int|list[str]],bytes]] = [
    (home, {}, b'home'), (named, dict(fields=3, self='s', _value='b'), b'3:s:b')]
  for fn, query, expected in cases:
    router = Router({'/': get_endpoint(fn)}, default_public=True)
    req = _make_request(query)
    handler = router.resolve_route(req).get_handler(req)
    handler.prepare_for_request(req)
    utest_val(expected, handler.handle_request(req).body)


@utest_run
def _() -> None:
  'A function **kwargs parameter collects the undeclared query params, converted to its annotated value type.'
  def search(request:Request, /, q:str, **filters:int) -> Response:
    return Response(body=f'{q}:{sorted(filters.items())}')

  def respond(query:dict[str,str|int|list[str]]) -> bytes:
    req = _make_request(query)
    handler = Router({'/': get_endpoint(search)}, default_public=True).resolve_route(req).get_handler(req)
    handler.prepare_for_request(req)
    body = handler.handle_request(req).body
    assert isinstance(body, bytes)
    return body

  utest(b'x:[]', respond, dict(q='x'))
  utest(b"x:[('filters', 3), ('request', 2), ('year', 1)]", respond, dict(q='x', year='1', request='2', filters='3'))
  utest_exc(BadRequestError, respond, dict(q='x', year='abc'))
  utest_exc(BadRequestError, respond, dict(q='x', year=['1', '2']))


@utest_run
def _() -> None:
  'A function decorated with functools.wraps is adapted using the signature and annotations of the wrapped function.'
  def traced[**P](fn:Callable[P,Response]) -> Callable[P,Response]:
    @wraps(fn)
    def wrapper(*args:P.args, **kwargs:P.kwargs) -> Response:
      response = fn(*args, **kwargs)
      response.headers['x-traced'] = '1'
      return response
    return wrapper

  @traced
  def item(request:Request, count:int) -> Response:
    return Response(body=f'{count}')

  req = _make_request(dict(count=3))
  handler = Router({'/': get_endpoint(item)}, default_public=True).resolve_route(req).get_handler(req)
  handler.prepare_for_request(req)
  response = handler.handle_request(req)
  utest_val(b'3', response.body)
  utest('1', response.headers.get, 'x-traced')


@utest_run
def _() -> None:
  'Reject function declaration errors before serving requests, each with its specific message.'
  def missing_request() -> Response:
    return Response()
  def wrong_request(request:int) -> Response:
    return Response()
  def wrong_name(req:Request) -> Response:
    return Response()
  def keyword_request(*, request:Request) -> Response:
    return Response()
  def variadic(request:Request, *values:int) -> Response:
    return Response()
  def kwargs_request(request:Request, **values:int) -> Response:
    return Response()
  def kwargs_unannotated(request:Request, /, **values) -> Response: # type: ignore[no-untyped-def] # Intentionally malformed.
    return Response()
  def unannotated(request:Request, count) -> Response: # type: ignore[no-untyped-def] # Intentionally malformed.
    return Response()
  def default(request:Request, count:int=1) -> Response:
    return Response()
  def wrong_return(request:Request) -> str:
    return ''
  def class_var(request:Request, count:ClassVar[int]) -> Response: # type: ignore[misc] # Intentionally malformed.
    return Response()
  def callable_field(request:Request, callback:Callable[[],int]) -> Response:
    return Response()
  async def asynchronous(request:Request) -> Response:
    return Response()
  def generator(request:Request) -> Response: # type: ignore[misc] # Intentionally malformed.
    yield Response()

  signature_msg = 'must have signature `(request, ...)` with named field parameters.'
  cases:list[tuple[Callable[...,Any],str]] = [
    (missing_request, signature_msg),
    (wrong_name, signature_msg),
    (keyword_request, signature_msg),
    (variadic, signature_msg),
    (kwargs_request, 'takes **values, so it must declare `request` as positional-only: `(request, /, ...)`.'),
    (kwargs_unannotated, '.values must be annotated.'),
    (wrong_request, '.request must be annotated as Request.'),
    (unannotated, '.count must be annotated.'),
    (default, 'parameters must not have defaults; use optional field types for missing values.'),
    (wrong_return, 'return must be annotated as Response or a Response subclass.'),
    (class_var, '.count: function fields cannot be ClassVar.'),
    (asynchronous, 'must be a synchronous function, not a coroutine or generator function.'),
    (generator, 'must be a synchronous function, not a coroutine or generator function.'),
  ]
  for fn, msg in cases:
    sep = '' if msg.startswith('.') else ' '
    utest_exc(TypeError(f'{fn.__qualname__}{sep}{msg}'), get_endpoint, fn)

  # Field type errors come from the Endpoint machinery when the class is generated.
  utest_exc(TypeError(f'unsupported field type: {Callable[[],int]!r}; callable types cannot be constructed from request params.'),
    get_endpoint, callable_field)
  utest_exc(TypeError('expected a plain function; received int: 3.'), get_endpoint, 3)


@utest_run
def _() -> None:
  'Endpoint: a JSON scalar for a list field with a custom converter is rejected before conversion.'
  req = _make_request(media_type='application/json', body=b'{"tags":"ab"}')
  ep = ListConverterEndpoint(req, path_params={})
  utest_exc(BadRequestError("Expected an array for parameter 'tags'."), ep.prepare_for_request, req)


@utest_run
def _() -> None:
  'Endpoint: errors for remaining entries do not reflect the client-chosen name.'
  private_input = 'private-person@example.test'
  requests = [
    _make_request(query={'q': 'x', private_input: 'abc'}), # Invalid value.
    _make_request(query={'q': 'x', private_input: ['1', '2']}), # Multiple values.
    _make_request(query={private_input: '1'}, media_type='application/x-www-form-urlencoded',
      body=f'q=x&{private_input}=2'.encode()), # Duplicate.
  ]
  for req in requests:
    try: remaining_fields(RemainingEndpoint, req)
    except BadRequestError as e:
      text = ''.join(format_exception(e))
      utest_val(False, private_input in text, desc='remaining entry error omits private input')
    else: utest_val('BadRequestError', 'no exception', desc='remaining entry error')


# Conversion failures and unknown parameter names must not reflect private input in ordinary tracebacks.
@utest_run
def _() -> None:
  private_input = 'private-person@example.test'
  for cls, params in ((IntEndpoint, {'id': private_input}), (IntEndpoint, {private_input: '1'}),
    (CustomConverterEndpoint, {'color': private_input})):
    try: endpoint_fields(cls, **params)
    except BadRequestError as e:
      text = ''.join(format_exception(e))
      utest_val(False, private_input in text, desc='endpoint traceback omits private input')
      if 'id' in params:
        utest_val(True, "Invalid value for parameter 'id'." in text, desc='declared parameter remains visible')
    else: raise AssertionError('Expected invalid endpoint input to fail.')
