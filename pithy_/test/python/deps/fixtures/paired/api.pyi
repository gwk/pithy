# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from .model import Record
from collections.abc import Sequence as result


def encode(obj:Record) -> result[str]: ...
