# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'Parse and format fixed durations from nanoseconds through weeks.'

import re
from math import inf, isfinite
from typing import cast, Literal, overload


_context_keywords_ = ['duration', 'duration parsing', 'seconds', 'time units', 'timeout', 'unit conversion']


type TimespanUnit = Literal['ns', 'us', 'ms', 's', 'm', 'h', 'd', 'w']


_suffix_to_seconds:frozendict[TimespanUnit,float] = frozendict({
  'ns': 1e-9,
  'us': 1e-6,
  'ms': 1e-3,
  's':  1.0,
  'm':  60.0,
  'h':  3600.0,
  'd':  86400.0,
  'w':  604800.0,
})

timespan_suffixes = tuple(_suffix_to_seconds)


# Match milliseconds before minutes.
_suffix_re = re.compile('|'.join(sorted(timespan_suffixes, key=len, reverse=True)))


def parse_timespan_as_seconds(timespan:str) -> float:
  '''
  Parse a finite duration such as `1.5h`, `1h30m` or `-1h0m3s` as seconds.

  Each segment is a number followed by a unit. Units must appear in strictly descending order.
  Only the last segment may use decimal points or exponents.
  A leading sign applies to the entire duration. Parsing formatted output recovers the displayed
  duration, including any rounding performed by `fmt_timespan`.
  '''
  if not timespan.endswith(timespan_suffixes):
    raise ValueError(f'invalid timespan (unrecognized suffix): {timespan!r}')

  text = timespan.lstrip()
  start = 1 if text.startswith(('+', '-')) else 0
  previous_scale = inf
  seconds = 0.0
  for match in _suffix_re.finditer(text):
    scale = _suffix_to_seconds[cast(TimespanUnit, match[0])]
    number = text[start:match.start()].strip()
    if scale >= previous_scale or number.startswith(('+', '-')):
      raise ValueError(f'invalid timespan: {timespan!r}')
    if match.end() < len(text) and not number.isdecimal():
      raise ValueError(f'expected an integer before the final segment: {timespan!r}')
    try: seconds += float(number) * scale
    except ValueError: raise ValueError(f'invalid timespan: {timespan!r}') from None
    previous_scale = scale
    start = match.end()

  if not isfinite(seconds):
    raise ValueError(f'nonfinite timespan: {timespan!r}')
  return -seconds if text.startswith('-') else seconds


@overload
def fmt_timespan(seconds:float, unit:TimespanUnit|None=None, *, places:int=0) -> str: ...

@overload
def fmt_timespan(seconds:float, unit:TimespanUnit|None=None, *, segments:int, show_zeros:bool=False) -> str: ...

def fmt_timespan(seconds:float, unit:TimespanUnit|None=None, *, places:int=0, segments:int=1, show_zeros:bool=False) -> str:
  '''
  Round finite seconds to the given unit with exactly `places` fractional digits.

  By default, choose the largest unit that fits the absolute duration. Promote to the next unit
  if rounding reaches its boundary. An explicit unit stays fixed.
  Start at seconds for zero and use at least nanoseconds for nonzero durations.

  With `segments`, count that many consecutive units starting at `unit` and round to the smallest one.
  Automatic selection starts high enough to fit all segments. Omit zero segments unless `show_zeros=True`.
  If all segments round to zero, show zero in the requested unit or `0s` for automatic segmented output.
  For example, `fmt_timespan(3603, 'h', segments=3)` returns `'1h3s'`, or `'1h0m3s'` with `show_zeros=True`.
  Specify either nonnegative `places` or positive `segments`.
  '''
  if not isfinite(seconds):
    raise ValueError(f'nonfinite seconds: {seconds!r}')
  if places < 0:
    raise ValueError('places must be nonnegative')
  if segments < 1:
    raise ValueError('segments must be positive')
  if places and segments > 1:
    raise ValueError('fractional places require a single segment')

  zero_unit = unit if unit is not None else 's'
  if unit is None:
    unit = _auto_unit(seconds, places, segments)
  elif unit not in _suffix_to_seconds:
    raise ValueError(f'invalid timespan suffix: {unit!r}')

  idx = timespan_suffixes.index(unit)
  if segments > idx + 1:
    raise ValueError(f'too many segments for {unit!r}: {segments}')
  units = timespan_suffixes[idx+1-segments:idx+1][::-1]
  value = seconds / _suffix_to_seconds[units[-1]]
  if not isfinite(value):
    raise ValueError(f'duration overflows {units[-1]}: {seconds!r}')
  if segments == 1:
    return f'{value:z.{places}f}{unit}'

  remaining = round(abs(value))
  sign = '-' if seconds < 0 and remaining else ''
  parts = []
  for suffix in units:
    scale = round(_suffix_to_seconds[suffix] / _suffix_to_seconds[units[-1]])
    count, remaining = divmod(remaining, scale)
    if count or show_zeros:
      parts.append(f'{count}{suffix}')
  return sign + ''.join(parts) if parts else f'0{zero_unit}'


def _auto_unit(seconds:float, places:int, segments:int) -> TimespanUnit:
  '''
  Choose the leading unit for the requested precision, allowing rounding to promote it.

  Reserve enough smaller units for all segments, even if the first few counts will be zero.
  For example, displaying 3ns with two segments requires starting at microseconds.
  '''
  magnitude = abs(seconds)
  minimum = segments - 1
  if not magnitude:
    minimum = max(minimum, timespan_suffixes.index('s'))

  # The first unit above the magnitude bounds the candidate at idx-1.
  for idx, unit in enumerate(timespan_suffixes):
    if idx > minimum and _suffix_to_seconds[unit] > magnitude:
      # Compare in the candidate's last unit. For example, 59.9s rounds to 1m with one segment
      # but stays at 59s900ms with two. Round the unit ratio to recover the exact integer boundary.
      scale = _suffix_to_seconds[timespan_suffixes[idx-segments]]
      if round(magnitude / scale, places) >= round(_suffix_to_seconds[unit] / scale):
        return unit
      return timespan_suffixes[idx-1]
  return timespan_suffixes[-1]
