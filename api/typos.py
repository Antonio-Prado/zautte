"""
Misspelled words in a question the search found nothing for.

«come si chiama il sgreario generale» found no passage at all: «sgreario» is in no page, and the
question without it was a little under the similarity threshold (0.489, the page of the Secretary
General first; written right, 0.554). So the answer was the fixed «Non ho trovato informazioni».

When the search gives nothing, a word of the question the index does not know is replaced by the
one word of the organisation's own vocabulary (the keywords of the known facts and the synonyms)
it is closest to, and the search is made once more. Only then: a question that found something is
never changed. The distance is the number of letters to add, remove, change or swap («rifuiti» is
one swap from «rifiuti», two letters from «rifugiati»), at most 1 for a short word and 2 for a long
one, and the first letter stays (a slip of the finger is rarely there: «descrivi» is not «scrivi»);
two words at the same distance leave the question as it is («residenzi»: «residenza» or
«residenze»).
Words with a capital letter after the first word are names («Franco Franchi»), never corrected.
"""
import re
from collections.abc import Callable, Iterable

# shorter words are left alone: one letter from too many others («tari», «sede», «orari»)
MIN_LENGTH = 5
# from this length a word can be two letters away
LONG_WORD = 8
_WORD_RE = re.compile(r"[^\W\d_]+")


def _words(text: str) -> list[str]:
    return [w for w in _WORD_RE.findall(str(text).lower()) if len(w) >= MIN_LENGTH]


def vocabulary(facts: Iterable[dict], synonyms: dict) -> frozenset[str]:
    """The words a question can be corrected to: those of the keywords of the known facts
    (`keywords`, `require_any`) and of the synonyms (the terms and the words they add)."""
    words: set[str] = set()
    for fact in facts:
        for field in ("keywords", "require_any"):
            for k in fact.get(field) or ():
                words.update(_words(k))
    for term, entry in synonyms.items():
        words.update(_words(term))
        added = entry.get("add") if isinstance(entry, dict) else entry
        if isinstance(added, list):
            for w in added:
                words.update(_words(w))
    return frozenset(words)


def distance(a: str, b: str, limit: int) -> int:
    """Letters to add, remove, change or swap (two next to each other) to make b from a; any value
    over limit is given as limit + 1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return min(prev[-1], limit + 1)


def closest(word: str, words: Iterable[str]) -> str | None:
    """The one word of `words` with the same first letter nearest to `word` within the allowed
    distance, or None (none near enough, or two at the same distance)."""
    limit = 2 if len(word) >= LONG_WORD else 1
    best: str | None = None
    best_d = limit + 1
    tie = False
    for w in words:
        if w[:1] != word[:1]:
            continue
        d = distance(word, w, limit)
        if d < best_d:
            best, best_d, tie = w, d, False
        elif d == best_d and d <= limit:
            tie = True
    return None if tie or best_d > limit else best


def corrected(query: str, words: frozenset[str], index_knows: Callable[[str], bool | None]) -> str:
    """The question with its misspelled words replaced (see the module), or the question as it is.
    index_knows(word): whether a passage of the index has the word; None (no word index) corrects
    nothing, since a word the index has is no misspelling."""
    if not words:
        return query
    out: list[str] = []
    last = 0
    first = True
    for m in _WORD_RE.finditer(query):
        word = m.group(0)
        is_first, first = first, False
        lower = word.lower()
        if len(word) < MIN_LENGTH or lower in words:
            continue
        # a name or an acronym: a capital letter anywhere but at the start of the question
        if not (word.islower() or (is_first and word[1:].islower())):
            continue
        known = index_knows(lower)
        if known is None:
            return query
        if known:
            continue
        fix = closest(lower, words)
        if fix is None:
            continue
        out.append(query[last:m.start()])
        out.append(fix.capitalize() if word[0].isupper() else fix)
        last = m.end()
    if not out:
        return query
    out.append(query[last:])
    return "".join(out)
