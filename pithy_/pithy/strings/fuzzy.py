# Dedicated to the public domain under CC0: https://creativecommons.org/publicdomain/zero/1.0/.

'Ranked subsequence matching for interactive searches over paths, identifiers and other strings.'

from typing import Iterable, NamedTuple


_context_keywords_ = ['fuzzy finder', 'fuzzy matching', 'fuzzy search', 'subsequence matching']


class FuzzyMatch(NamedTuple):
  candidate:str
  score:int
  indices:tuple[int,...]


def fuzzy_matches(query:str, candidates:Iterable[str]) -> list[FuzzyMatch]:
  '''
  Return matches in descending score order, preserving input order for ties and retaining duplicates.
  An empty query matches every candidate with score zero.
  '''
  matches = [FuzzyMatch(candidate, *match) for candidate in candidates if (match := fuzzy_match(query, candidate)) is not None]
  matches.sort(key=lambda match: match.score, reverse=True)
  return matches


def fuzzy_match(query:str, candidate:str) -> tuple[int,tuple[int,...]]|None:
  '''
  Return the highest score and corresponding candidate indices, or None if the query is not a subsequence.
  Characters are compared individually with casefold() so indices always refer to the original string.

  Each exact case match earns 1 point. Matching the first character earns 10, matching after a separator earns 8,
  and matching a lower-to-upper case transition earns 7. Consecutive matches earn 13 instead of a boundary bonus.
  Each skipped character before or between matches costs 1 point. Trailing characters are free.
  '''
  if not query: return 0, ()
  if len(query) > len(candidate): return None

  # Greedy matching rejects misses and bounds the left edge of each row of the dynamic program.
  folded = list(map(str.casefold, candidate))
  starts:list[int] = []
  start = 0
  for char in query:
    try: idx = folded.index(char.casefold(), start)
    except ValueError: return None
    starts.append(idx)
    start = idx + 1

  # Each row scores a query prefix by its final candidate index. Keep only predecessors for traceback.
  slack = len(candidate) - len(query)
  scores = {j: _boundary_bonus(candidate, j) + (query[0] == candidate[j]) - j
    for j in range(starts[0], slack+1) if folded[j] == folded[starts[0]]}
  parents:list[dict[int,int]] = []
  for i in range(1, len(query)):
    prev = scores
    scores = {}
    parent:dict[int,int] = {}
    parents.append(parent)
    best_idx = starts[i-1]
    best_score = prev[best_idx]
    for j in range(best_idx+1, slack+i+1):
      # Carry the best earlier prefix forward, charging one point per skipped character.
      adjacent = prev.get(j-1)
      if adjacent is not None and adjacent > best_score:
        best_idx = j-1
        best_score = adjacent

      if folded[j] == folded[starts[i]]:
        score = best_score + _boundary_bonus(candidate, j)
        parent[j] = best_idx
        if adjacent is not None and adjacent + 13 > score:
          parent[j] = j-1
          score = adjacent + 13
        scores[j] = score + (query[i] == candidate[j])
      best_score -= 1

  end = max(scores, key=scores.__getitem__)
  indices = [end]
  idx = end
  for row in reversed(parents):
    idx = row[idx]
    indices.append(idx)
  return scores[end], tuple(reversed(indices))


def _boundary_bonus(candidate:str, idx:int) -> int:
  if idx == 0: return 10
  prev = candidate[idx-1]
  if prev in '/_- ': return 8
  if prev.islower() and candidate[idx].isupper(): return 7
  return 0
