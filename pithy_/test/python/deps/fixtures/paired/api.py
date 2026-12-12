# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from .model import Record
from json import dumps as result


def encode(obj:Record) -> str: return result(obj)
