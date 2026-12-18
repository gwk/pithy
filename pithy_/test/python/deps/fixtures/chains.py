# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

# References into modules outside the targets. Each function uses a different package so that the cases stay independent.

import email.mime.text as mime_text
import importlib
import os.path
import urllib
from concurrent import futures
from urllib.parse import urlsplit


def via_dotted_import() -> str:
  return os.path.join('a', 'b')


def via_dotted_alias() -> object:
  return mime_text.MIMEText('a')


def via_top_level_import() -> object:
  return importlib.util.find_spec('os')


def via_from_import() -> object:
  return futures.wait([])


def via_from_module() -> object:
  return urllib.parse.unquote(urlsplit('a').path)
