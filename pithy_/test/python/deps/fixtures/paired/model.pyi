# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from typing import NamedTuple


class Record(NamedTuple):
  value:int


  def size(self) -> int: ...
