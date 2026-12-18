# pithy.web

`pithy.web` provides an HTTP 1.1 web server framework.
The web developer creates Endpoint subclasses, each of which defines a handler method per accepted HTTP method
(`get`, `post`, etc.), optionally paired with an inner fields class of the same name (`Get`, `Post`, etc.).
The router dispatches to that endpoint, and a fresh fields instance for the request method is constructed.
The fields object is filled and validated from path params, query params, and body params, then passed to the handler.

For example, `uid` comes from the route, GET takes a `tab` query parameter, and POST takes `name` and `email` body fields:

```python
class UserEndpoint(Endpoint):
  max_body_bytes = 4096

  class Get:
    uid:int
    tab:str

  @allow_public
  def get(self, request:Request, fields:Get) -> Response:
    return Response(body=f'{fields.uid}: {fields.tab}')

  class Post:
    uid:int
    name:str
    email:str

  @requires_privileges('users:write')
  def post(self, request:Request, fields:Post) -> Response:
    return Response(body=f'{fields.uid}: {fields.name} <{fields.email}>')

router = Router({'/users/{uid:int}': UserEndpoint})
```

Import the `allow_public` and `requires_privileges` decorators from `pithy.web.auth`. POST requires the `users:write` privilege.
The handler must separately check whether the caller may modify the particular `uid`.

For simple GET routes, decorate and register a function directly:

```python
@allow_public
def user(request:Request, uid:int, tab:str) -> Response:
  return Response(body=f'{uid}: {tab}')

router = Router({'/users/{uid:int}': user})
```

The router adapts the function with `pithy.web.endpoint.get_endpoint`, which generates an `Endpoint` subclass accepting GET and HEAD.
Parameters after `request` are path and query fields following the `Endpoint.Get` rules; defaults are rejected, so optional fields use `T|None`.
A `**kwargs:V` parameter collects undeclared query params, like `Endpoint.remaining_field`; `request` must then be positional-only.

Goals:
* identify developer errors rather than ignore them;
* reject weird requests with missing or extra parameters;
* reduce boilerplate;
* generally make development easier while remaining simple.

## Request Lifecycle and Access Control

After constructing a Request, the server drives a fixed lifecycle; the `WebApp` docstring in `app.py` lists the steps and exceptions.
An application overrides only the hooks it needs:
* `check_request` checks deployment-wide constraints before authentication. `pithy.web.auth.SameOriginCheck`, constructed once from the deployment's public origin, refuses cross-site requests except top-level GET navigations, so inbound links and sign-in redirects work; exempt any path that must accept cross-site posts before calling it.
* `authenticate` returns a frozen `AuthenticationResult`, imported from `pithy.web.auth`. The server copies its `is_authenticated` and `privileges` fields to the request. Unauthenticated callers must have no privileges; authenticated callers may have none. Invalid credentials that the client explicitly presented raise `UnauthorizedError`, but a stale session cookie should return `AuthenticationResult()`; malformed authentication results are programming errors. Store application user data in `request.ctx`.
* `www_authenticate` or `www_authenticate_for` supplies the challenge that the server adds to 401 responses without a `WWW-Authenticate` header. Page apps can instead override `error_response` to redirect a 401 to a sign-in page.
* `error_response` shapes application error bodies; `finish_response` applies policy headers to normal responses and those errors. Protocol rejections and bare error responses bypass both hooks: a failed body read produces the status of its `ClientProtocolError`, such as 400 or 408, and an unhandled exception a 500.

Declare every Endpoint method or GET function with `@allow_public`, `@requires_authenticated` or `@requires_privileges('privilege', ...)`.
To give every method of a route handler class the same policy, decorate the class instead; low-level handlers such as FilesHandler declare only this way.
Use `@requires_authenticated` for any authenticated caller. Privilege names match exactly; no names are reserved and punctuation has no special meaning.
The decorators declare a frozen `Access` value with `requires_authentication` and `privileges` fields.
The Router validates and snapshots declarations at registration with `pithy.web.auth.freeze_access`, which defines the rules.
Its `resolve_route` method returns a `ResolvedRoute` without constructing a handler.
The server checks the resolved destination's `required_access` before calling its `get_handler` method or reading a body.
Decorators only attach metadata; direct function calls do not enforce access. See `pithy.web.auth` for the contract and explicit checks.
The Starlette adapter in `pithy.web.starlette` enforces the same declarations using `user.is_authenticated` and auth scopes; see its `endpoint_adapter` docstring.

`Router` and `RouterApp` accept `default_public=True` for applications that permit undeclared routes; explicit restrictions still apply.
By default the Router conceals restricted routes from anonymous callers: unknown paths and unaccepted methods of routes with any restricted method get the same 401 as restricted routes and methods.
Pass `conceal_from='unprivileged'` to also hide from authenticated callers the routes and methods that their privileges do not permit; choose this when anyone can create an account. Pass `conceal_from='none'` to report 404 and 405 to everyone.
Route concealment does not cover record-level checks: a handler that refuses access to a particular record should answer as it would for a missing one, e.g. with 404.
For a simple WebApp, decorate `handle_request`; its declaration is validated and snapshotted when the subclass is defined.
The default `resolve_destination` returns an `AppDestination` for the app itself. RouterApp overrides that hook to return a resolved route.
Both participate in the same server authorization step. A custom resolver must return a `Destination` with explicit requirements and defer handler construction to `get_handler`.

## Streaming Responses

`Response.body` accepts an iterator of byte chunks, which the native server sends through a separate bounded stream pool using HTTP chunked encoding.
Pithy owns iterator cleanup, stream admission, connection limits and transport deadlines; applications supply the data.
For server-sent events, use `SseResponse`, `SseEvent` and `SseChannel` from `pithy.web.sse`; that module documents publishing, heartbeats, cancellation and reconnection responsibilities.
Both SSE responses and the native server impose a finite configurable stream lifetime.
At the lifetime limit or shutdown, an SSE response ends normally, while the native server aborts any other unfinished iterator response so that the client can detect the truncation.
Custom iterators must cooperate by returning periodically; Pithy cannot interrupt arbitrary application code.

## Browser Regression Tests

The `/tests` page of the dev app (`python3 -m pithy.web.dev`) runs the browser regression checks.
Run it in both Chromium and WebKit when changing `static/` scripts or stylesheets; `just check` does not run these checks.
The page is the regression test for both engines, so do not skip them.
Automation can await the `window.pithyDevTests` promise on that page; `dev/tests.py` describes the result.
To minimize output, return only the status and the failed results.

The page runs style checks in a scratch frame, then each fixture page in `dev/static/tests/` in its own frame.
Add a fixture page by loading `suite.js` in it and listing it in `fixture_pages` in `dev/tests.py`.
Put its checks in a separate script file, because the dev app's Content-Security-Policy refuses inline scripts.
