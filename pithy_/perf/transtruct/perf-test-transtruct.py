#!/usr/bin/env python3
# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'''
Performance test for pithy.transtruct.Transtructor.transtruct.

Each benchmark transtructs one parsed JSON file into dataclasses that model it.
The data files are shared with the pithy.json.fmt perf test and are fetched by build/update-json-data.bash.
By default this runs every benchmark; arguments select benchmarks by name.
* citm: the nativejson-benchmark citm_catalog.json; many small dataclasses and str-keyed dicts.
* twitter: the nativejson-benchmark twitter.json; wide dataclasses and optional fields.
* canada: the nativejson-benchmark canada.json; few dataclasses around deeply nested lists of floats.

JSON parsing is not timed. Timing follows the pithy.json.fmt perf test:
the batch repetition count is calibrated from a single warm run to hit `target_batch_time`,
and the best (minimum) batch is reported.
'''

from collections.abc import Callable
from dataclasses import dataclass
from json import loads
from pathlib import Path
from sys import argv
from time import perf_counter
from typing import Any

from pithy.transtruct import Transtructor


data_dir = Path(__file__).resolve().parent.parent / 'json/fmt/data'

target_batch_time = 0.3 # Seconds. Long enough to judge changes of a few percent, short enough for quick iteration.
num_batches = 5


def main() -> None:
  names = argv[1:] or list(benchmarks)
  for name in names:
    if name not in benchmarks: exit(f'error: unknown benchmark {name!r}; choose from {list(benchmarks)}.')
  for name in names:
    rel_path, desired_type = benchmarks[name]
    path = data_dir / rel_path
    if not path.exists(): exit(f'error: missing data file {path}; run build/update-json-data.bash first.')
    time_benchmark(name, loads(path.read_bytes()), desired_type)


def time_benchmark(name:str, val:Any, desired_type:type) -> None:
  ttor = Transtructor(strict=True, sensitive=False)
  def run() -> Any: return ttor.transtruct(desired_type, val)
  run() # Warm up, including the construction of the cached transtructor functions.
  start = perf_counter()
  run()
  single_time = perf_counter() - start
  reps = max(1, round(target_batch_time / single_time))
  best = min(time_batch(run, reps) for _ in range(num_batches))
  print(f'{name:10} x{reps:<5} {best/reps*1e3:8.3f} ms/run')


def time_batch(run:Callable[[],Any], reps:int) -> float:
  start = perf_counter()
  for _ in range(reps):
    run()
  return perf_counter() - start


# citm_catalog.json.

@dataclass
class CitmEvent:
  description: str|None
  id: int
  logo: str|None
  name: str
  subTopicIds: list[int]
  subjectCode: str|None
  subtitle: str|None
  topicIds: list[int]


@dataclass
class CitmPrice:
  amount: int
  audienceSubCategoryId: int
  seatCategoryId: int


@dataclass
class CitmArea:
  areaId: int
  blockIds: list[int]


@dataclass
class CitmSeatCategory:
  areas: list[CitmArea]
  seatCategoryId: int


@dataclass
class CitmPerformance:
  eventId: int
  id: int
  logo: str|None
  name: str|None
  prices: list[CitmPrice]
  seatCategories: list[CitmSeatCategory]
  seatMapImage: str|None
  start: int
  venueCode: str


@dataclass
class CitmCatalog:
  areaNames: dict[str,str]
  audienceSubCategoryNames: dict[str,str]
  blockNames: dict[str,str]
  events: dict[str,CitmEvent]
  performances: list[CitmPerformance]
  seatCategoryNames: dict[str,str]
  subTopicNames: dict[str,str]
  subjectNames: dict[str,str]
  topicNames: dict[str,str]
  topicSubTopics: dict[str,list[int]]
  venueNames: dict[str,str]


# twitter.json.

@dataclass
class TwitterUrl:
  display_url: str
  expanded_url: str
  indices: list[int]
  url: str


@dataclass
class TwitterUrls:
  urls: list[TwitterUrl]


@dataclass
class TwitterUserEntities:
  description: TwitterUrls
  url: TwitterUrls|None = None


@dataclass
class TwitterUser:
  contributors_enabled: bool
  created_at: str
  default_profile: bool
  default_profile_image: bool
  description: str
  entities: TwitterUserEntities
  favourites_count: int
  follow_request_sent: bool
  followers_count: int
  following: bool
  friends_count: int
  geo_enabled: bool
  id: int
  id_str: str
  is_translation_enabled: bool
  is_translator: bool
  lang: str
  listed_count: int
  location: str
  name: str
  notifications: bool
  profile_background_color: str
  profile_background_image_url: str
  profile_background_image_url_https: str
  profile_background_tile: bool
  profile_image_url: str
  profile_image_url_https: str
  profile_link_color: str
  profile_sidebar_border_color: str
  profile_sidebar_fill_color: str
  profile_text_color: str
  profile_use_background_image: bool
  protected: bool
  screen_name: str
  statuses_count: int
  time_zone: str|None
  url: str|None
  utc_offset: int|None
  verified: bool
  profile_banner_url: str|None = None


@dataclass
class TwitterHashtag:
  indices: list[int]
  text: str


@dataclass
class TwitterMention:
  id: int
  id_str: str
  indices: list[int]
  name: str
  screen_name: str


@dataclass
class TwitterSize:
  h: int
  resize: str
  w: int


@dataclass
class TwitterSizes:
  large: TwitterSize
  medium: TwitterSize
  small: TwitterSize
  thumb: TwitterSize


@dataclass
class TwitterMedia:
  display_url: str
  expanded_url: str
  id: int
  id_str: str
  indices: list[int]
  media_url: str
  media_url_https: str
  sizes: TwitterSizes
  type: str
  url: str
  source_status_id: int|None = None
  source_status_id_str: str|None = None


@dataclass
class TwitterEntities:
  hashtags: list[TwitterHashtag]
  symbols: list[Any]
  urls: list[TwitterUrl]
  user_mentions: list[TwitterMention]
  media: list[TwitterMedia]|None = None


@dataclass
class TwitterStatusMetadata:
  iso_language_code: str
  result_type: str


@dataclass
class TwitterRetweetedStatus:
  contributors: None
  coordinates: None
  created_at: str
  entities: TwitterEntities
  favorite_count: int
  favorited: bool
  geo: None
  id: int
  id_str: str
  in_reply_to_screen_name: str|None
  in_reply_to_status_id: int|None
  in_reply_to_status_id_str: str|None
  in_reply_to_user_id: int|None
  in_reply_to_user_id_str: str|None
  lang: str
  metadata: TwitterStatusMetadata
  place: None
  retweet_count: int
  retweeted: bool
  source: str
  text: str
  truncated: bool
  user: TwitterUser
  possibly_sensitive: bool|None = None


@dataclass
class TwitterStatus(TwitterRetweetedStatus):
  retweeted_status: TwitterRetweetedStatus|None = None
  #^ Not `TwitterStatus|None`, because transtruct does not support recursive types.


@dataclass
class TwitterSearchMetadata:
  completed_in: float
  count: int
  max_id: int
  max_id_str: str
  next_results: str
  query: str
  refresh_url: str
  since_id: int
  since_id_str: str


@dataclass
class TwitterSearch:
  statuses: list[TwitterStatus]
  search_metadata: TwitterSearchMetadata


# canada.json.

@dataclass
class CanadaGeometry:
  type: str
  coordinates: list[list[list[float]]]


@dataclass
class CanadaFeature:
  type: str
  properties: dict[str,str]
  geometry: CanadaGeometry


@dataclass
class CanadaFeatureCollection:
  type: str
  features: list[CanadaFeature]


benchmarks:dict[str,tuple[str,type]] = {
  'citm': ('nativejson-benchmark/citm_catalog.json', CitmCatalog),
  'twitter': ('nativejson-benchmark/twitter.json', TwitterSearch),
  'canada': ('nativejson-benchmark/canada.json', CanadaFeatureCollection),
}


if __name__ == '__main__': main()
