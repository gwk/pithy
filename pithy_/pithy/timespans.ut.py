# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

from pithy.timespans import fmt_timespan, parse_timespan_as_seconds, timespan_suffixes
from utest import utest, utest_exc, utest_val


# Segments rely on the suffixes being ordered from shortest to longest duration.
utest_val(('ns', 'us', 'ms', 's', 'm', 'h', 'd', 'w'), timespan_suffixes, 'timespan_suffixes')


# parse_timespan_as_seconds: each unit.
utest(1e-9,         parse_timespan_as_seconds, '1ns')
utest(1e-6,         parse_timespan_as_seconds, '1us')
utest(1e-3,         parse_timespan_as_seconds, '1ms')
utest(1.0,          parse_timespan_as_seconds, '1s')
utest(60.0,         parse_timespan_as_seconds, '1m')
utest(3600.0,       parse_timespan_as_seconds, '1h')
utest(86400.0,      parse_timespan_as_seconds, '1d')
utest(604800.0,     parse_timespan_as_seconds, '1w')

# Fractional values.
utest(0.5,    parse_timespan_as_seconds, '500ms')
utest(90.0,   parse_timespan_as_seconds, '1.5m')
utest(5400.0, parse_timespan_as_seconds, '1.5h')

# 's' suffix must not match inside 'ms', 'ns', or 'us'.
utest(1e-3, parse_timespan_as_seconds, '1ms')
utest(1e-9, parse_timespan_as_seconds, '1ns')

# Errors.
for suffix in ('mo', 'y'):
  utest_exc(ValueError, parse_timespan_as_seconds, '1' + suffix)
  utest_exc(ValueError, fmt_timespan, 1, suffix)

utest_exc(ValueError("invalid timespan (unrecognized suffix): 'abc'"), parse_timespan_as_seconds, 'abc')
utest_exc(ValueError("invalid timespan (unrecognized suffix): '1x'"),  parse_timespan_as_seconds, '1x')
utest_exc(ValueError("invalid timespan (unrecognized suffix): ''"),    parse_timespan_as_seconds, '')
utest_exc(ValueError("invalid timespan: 'nans'"),                      parse_timespan_as_seconds, 'nans')


# A single sign applies to all segments.
utest(-3603.0, parse_timespan_as_seconds, '-1h3s')
utest(-3.0, parse_timespan_as_seconds, '-0m3s')
utest(3723.5, parse_timespan_as_seconds, '+1h2m3.5s')
utest(0.001, parse_timespan_as_seconds, '1e-3s')
utest(60.001, parse_timespan_as_seconds, '1m1ms')
utest(5400.0, parse_timespan_as_seconds, '1h30m')
utest(5430.0, parse_timespan_as_seconds, '1h30.5m')
utest(3600.5, parse_timespan_as_seconds, '1h5e-1s')
for invalid in ('1.5h30m', '1.0h30m', '1e-1h30m', '1h2.5m3s'):
  utest_exc(ValueError, parse_timespan_as_seconds, invalid)

for invalid in ('1m2h', '1s2s', '1h-2m', '1h+2m', '--1s', '1hs', '1m2', '1h?3s', 's'):
  utest_exc(ValueError, parse_timespan_as_seconds, invalid)

for invalid in ('infs', '-infh', 'NaNm', '1e999s', '1e308w', '1h1e999m'):
  utest_exc(ValueError, parse_timespan_as_seconds, invalid)

for nonfinite in (float('nan'), float('inf'), -float('inf')):
  utest_exc(ValueError, fmt_timespan, nonfinite)
  utest_exc(ValueError, fmt_timespan, nonfinite, 'h', segments=3)
utest_exc(ValueError, fmt_timespan, 1e308, 'ns')


# fmt_timespan.
utest('2m', fmt_timespan, 90, 'm')
utest('1.50m', fmt_timespan, 90, unit='m', places=2)
utest('1.24s', fmt_timespan, 1.236, 's', places=2)
utest('0s', fmt_timespan, -0.1, 's')
utest('1h', fmt_timespan, 3723, 'h', segments=1)
utest('1h2m3s', fmt_timespan, 3723, 'h', segments=3)
utest('-1h0m3s', fmt_timespan, -3603, 'h', segments=3, show_zeros=True)
utest('0h', fmt_timespan, -0.1, 'h', segments=3)
utest('0h0m0s', fmt_timespan, -0.1, 'h', segments=3, show_zeros=True)
utest('1h0m0s', fmt_timespan, 3599.6, 'h', segments=3, show_zeros=True)
utest('1h3m', fmt_timespan, 3751, 'h', segments=2)
utest('1s2ms3us4ns', fmt_timespan, 1.002003004, 's', segments=4)
utest('1w1d', fmt_timespan, 8*86400, 'w', segments=2)
utest_exc(ValueError, fmt_timespan, 1, 'x')
utest('1.0s', fmt_timespan, 1, 's', places=1, segments=1)
utest_exc(ValueError, fmt_timespan, 1, 's', places=1, segments=2)
utest_exc(ValueError, fmt_timespan, 1, 's', segments=0)
utest_exc(ValueError, fmt_timespan, 1, 's', places=-1)
utest_exc(ValueError, fmt_timespan, 1, 's', segments=-1)
utest_exc(ValueError, fmt_timespan, 1, 'ns', segments=2)


# Automatic units and compact segments.
utest('0s', fmt_timespan, 0)
utest('0ns', fmt_timespan, 1e-12)
utest('3ns', fmt_timespan, 3e-9)
utest('0us3ns', fmt_timespan, 3e-9, segments=2, show_zeros=True)
utest('-1.50ms', fmt_timespan, -0.0015, places=2)
utest('1m', fmt_timespan, 60)
utest('1h2m3s', fmt_timespan, 3723, segments=3)
utest('3s', fmt_timespan, 3, 'm', segments=2)
utest('0m3s', fmt_timespan, 3, 'm', segments=2, show_zeros=True)
utest('-1h3s', fmt_timespan, -3603, segments=3)
utest('1h', fmt_timespan, 3599.6, 'h', segments=3)
utest('0s', fmt_timespan, 0, segments=3)
utest('0s', fmt_timespan, 0, segments=8)
utest('0s', fmt_timespan, 1e-12, segments=2)
utest('0w0d0h0m0s0ms0us0ns', fmt_timespan, 0, segments=8, show_zeros=True)
utest('0w', fmt_timespan, 0, 'w', segments=8)
utest_exc(ValueError, fmt_timespan, 1, segments=9)


# Promote only automatic units, using the precision of the last displayed segment.
utest('1m', fmt_timespan, 59.9)
utest('60s', fmt_timespan, 59.9, 's')
utest('59.9s', fmt_timespan, 59.9, places=1)
utest('-1.0m', fmt_timespan, -59.99, places=1)
utest('1s', fmt_timespan, 0.9999)
utest('59s900ms', fmt_timespan, 59.9, segments=2)
utest('1h0m', fmt_timespan, 3599.9, segments=2, show_zeros=True)
utest('60m0s', fmt_timespan, 3599.9, 'm', segments=2, show_zeros=True)
utest('1h', fmt_timespan, 3599.9, segments=2)
utest('1w', fmt_timespan, 6.9*86400)
utest('52w1d', fmt_timespan, 365*86400, segments=2)


# Round trips at the displayed precision.
utest(90.0, parse_timespan_as_seconds, fmt_timespan(90.1, 'm', places=2))
utest(3600.0, parse_timespan_as_seconds, fmt_timespan(3599.9, segments=2))
for show_zeros in (False, True):
  for duration in (0.0, -3.0, 3603.0, -694923.125, 1.002003004):
    formatted = fmt_timespan(duration, 'w', segments=8, show_zeros=show_zeros)
    utest(duration, parse_timespan_as_seconds, formatted)
