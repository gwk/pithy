# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

import pithy

from ..reload import DevServerCmd
from ..request import Request
from ..response import Response
from ..router import RouterApp
from ..server import ServerConfig, WebServer
from ..static import pithy_web_static_dir_path
from .pages import DevStaticFiles
from .routes import routes


_context_keywords_ = ['demo application', 'development server', 'hot reload', 'http', 'web framework']


'''
DevApp is a web app for devolpers to explore the web framework.
For integration tests, see `pithy.web.testapp`.
'''


def main() -> None:
  'Parent process (watcher) entrypoint.'
  # Static assets are read on each request, so editing them needs no restart.
  DevServerCmd.parse_or_exit().serve(run, watch=[pithy], ignore=[pithy_web_static_dir_path(), DevStaticFiles.local_dir])


def run(config:ServerConfig) -> None:
  'The child process (reloaded) entrypoint.'
  app = DevApp()
  server = WebServer(app=app, config=config)
  server.serve_forever()


class DevApp(RouterApp):

  def __init__(self) -> None:
    super().__init__(routes=routes, default_public=True)


  def finish_response(self, request:Request, response:Response) -> Response:
    'Apply the strict Content-Security-Policy to every response that does not set its own.'
    response.headers.setdefault('content-security-policy', content_security_policy)
    return response



content_security_policy = '; '.join([
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  #^ Temporary: pithy.html.charts passes values in style attributes until released Safari supports typed `attr()`.
  "img-src 'self' blob: data:",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'self'",
])
'''
The dev app's Content-Security-Policy.

It permits only same-origin resources and refuses inline scripts, event handler attributes and `eval`.
Inline styles are temporarily allowed for charts.
This keeps the demo pages honest about which pithy features work under a strict policy.
'''


if __name__ == '__main__': main()
