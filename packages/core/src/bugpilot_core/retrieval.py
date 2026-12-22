"""Ranking of project knowledge, without a database, a vector store or a model.

Three ways of looking are combined, because each one misses what another finds: the meaning of the
question (vectors), its words (BM25) and the exact names in it, such as REQ-12 or POST /api/orders."""
import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

# Reciprocal rank fusion. A larger number makes the first places count less.
RRF_K = 5
# An exact name is a stronger sign than a place in a ranking. Words alone mislead more often than
# the meaning. Both numbers were chosen with the development questions of `bugpilot eval rag`.
WEIGHTS = {"exact": 3.0, "words": 0.25, "meaning": 1.0}
STOPWORDS = frozenset(
    "a an and are as at be been but by can do does for from has have how if in into is it its may "
    "must no not of on or shall should so such that the their then there these they this to was "
    "what when where which who will with would you your".split())
METHOD = r"(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)"
NAMES = re.compile(
    rf"\bREQ-\d+\b|\b{METHOD}\s+/[\w/{{}}:.-]*|(?<![\w/])/[\w{{}}:.-]+(?:/[\w{{}}:.-]+)*|"
    r"\b[\w-]+(?:/[\w.-]+)+\.\w{1,5}\b|\b[a-z]+(?:[A-Z][a-z0-9]+)+\b|\b[a-z0-9]+(?:_[a-z0-9]+)+\b|"
    r"[“\"]([^”\"]{2,80})[”\"]")


@dataclass
class Record:
    """One thing that can be found."""
    id: str
    text: str
    # document, requirement, api, code, screen, finding, fact
    kind: str = "document"
    # Its exact name, such as REQ-12, POST /api/orders or /orders/new.
    ref: str = ""
    title: str = ""
    source: str = ""
    ordinal: int = 0
    version: str = ""
    line_start: int | None = None
    line_end: int | None = None


@dataclass
class Match:
    record: Record
    score: float
    # Which ways of looking found it.
    found_by: list[str] = field(default_factory=list)


def stem(word: str) -> str:
    """Enough to match “orders” with “order” and “refunded” with “refund”."""
    if len(word) < 4 or word.endswith("ss"):
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if re.search(r"(ss|sh|ch|x|z)es$", word):
        return word[:-2]
    if word.endswith("s") and not word.endswith("us"):
        return word[:-1]
    for ending in ("ing", "ed"):
        if word.endswith(ending) and len(word) >= len(ending) + 4:
            return word[:-len(ending)]
    return word


def words_of(text: str) -> list[str]:
    """The words of a text. Parts of camelCase and snake_case names count too."""
    found = []
    for token in re.findall(r"[^\W_]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)):
        lower = token.casefold()
        if lower not in STOPWORDS and (len(lower) > 1 or lower.isdigit()):
            found.append(stem(lower))
    return found


def names_in(query: str) -> list[str]:
    """Exact names that a question mentions."""
    return list(dict.fromkeys((match[1] or match[0]).strip() for match in NAMES.finditer(query)))


class WordIndex:
    """BM25 over the records of one project."""

    def __init__(self, records: Sequence[Record], k1: float = 1.2, b: float = 0.75) -> None:
        self.records, self.k1, self.b = records, k1, b
        self.places = {item.id: place for place, item in enumerate(records)}
        # A title says what a part is about, so its words count twice.
        self.counts = [Counter(words_of(f"{item.ref} {item.title} {item.title} {item.text}"))
                       for item in records]
        self.lengths = [sum(count.values()) for count in self.counts]
        self.average = (sum(self.lengths) / len(self.lengths)) if records else 0
        self.holders: Counter[str] = Counter()
        for count in self.counts:
            self.holders.update(count.keys())

    def search(self, query: str, limit: int) -> list[str]:
        total = len(self.records)
        scores: list[tuple[float, int]] = []
        wanted = [word for word in dict.fromkeys(words_of(query)) if self.holders[word]]
        for index, count in enumerate(self.counts):
            score = 0.0
            for word in wanted:
                if times := count[word]:
                    rare = math.log(1 + (total - self.holders[word] + 0.5) / (self.holders[word] + 0.5))
                    size = self.k1 * (1 - self.b + self.b * self.lengths[index] / self.average)
                    score += rare * times * (self.k1 + 1) / (times + size)
            if score > 0:
                scores.append((-score, index))
        return [self.records[index].id for _, index in sorted(scores)[:limit]]

    def covers(self, query: str) -> bool:
        """Does one record have most words of the question? Then it is about it, whatever a model says."""
        wanted = set(words_of(query))
        return any(sum(word in count for word in wanted) * 2 > len(wanted) for count in self.counts)

    def exact(self, query: str, limit: int) -> list[str]:
        """Records whose name is in the question come first, then those that mention the name."""
        names = [name.casefold() for name in names_in(query)]
        if not names:
            return []
        called, mentioned = [], []
        for item in self.records:
            ref, text = item.ref.casefold(), item.text.casefold()
            if ref and any(ref == name or ref.endswith(f" {name}") for name in names):
                called.append(item.id)
            elif any(re.search(rf"(?<![\w/-]){re.escape(name)}(?![\w-])", text) for name in names):
                mentioned.append(item.id)
        return [*called, *mentioned][:limit]


def fuse(rankings: dict[str, list[str]]) -> list[tuple[str, float, list[str]]]:
    """Join several rankings by the places in them, because their scores cannot be compared."""
    scores: dict[str, float] = {}
    found_by: dict[str, list[str]] = {}
    for way, ranking in rankings.items():
        for place, key in enumerate(ranking):
            scores[key] = scores.get(key, 0) + WEIGHTS.get(way, 1.0) / (RRF_K + place + 1)
            found_by.setdefault(key, []).append(way)
    return [(key, score, found_by[key]) for key, score in sorted(
        scores.items(), key=lambda item: (-item[1], item[0]))]


def assemble(matches: Iterable[Match], records: Sequence[Record], limit: int,
             max_chars: int) -> list[dict]:
    """The best matches with the text around them, each with the place it can be checked at.

    Neighbours of the same section are added, because half a rule is often a wrong rule. The whole
    result stays inside `max_chars`, and no text is given twice."""
    by_place = {(item.source, item.ordinal): item for item in records if item.kind == "document"}
    used: set[str] = set()
    result: list[dict] = []
    room = max_chars
    for match in matches:
        item = match.record
        if len(result) >= limit:
            break
        if item.id in used or any(other["content"] == item.text for other in result):
            continue
        parts = [item]
        if item.kind == "document" and item.title:
            for step in (-1, 1):
                place = item.ordinal + step
                while (other := by_place.get((item.source, place))) and other.title == item.title \
                        and other.id not in used \
                        and sum(len(part.text) for part in parts) + len(other.text) <= max_chars // 3:
                    parts.insert(0, other) if step < 0 else parts.append(other)
                    place += step
        text = "\n\n".join(part.text for part in parts)
        if len(text) > room:
            parts, text = [item], item.text
            if len(text) > room:
                continue
        room -= len(text)
        used.update(part.id for part in parts)
        result.append({
            "id": item.id, "source": item.source, "ordinal": item.ordinal, "content": text,
            "score": round(match.score, 6), "kind": item.kind, "ref": item.ref, "title": item.title,
            "version": item.version, "found_by": match.found_by,
            "line_start": min((part.line_start for part in parts if part.line_start), default=None),
            "line_end": max((part.line_end for part in parts if part.line_end), default=None)})
    return result


# Measuring, with questions whose right answers are known

def recall_at(found: Sequence[str], right: set[str], k: int) -> float:
    return len(right & set(found[:k])) / len(right) if right else 0.0


def precision_at(found: Sequence[str], right: set[str], k: int) -> float:
    top = found[:k]
    return sum(item in right for item in top) / len(top) if top else 0.0


def reciprocal_rank(found: Sequence[str], right: set[str]) -> float:
    return next((1 / place for place, item in enumerate(found, 1) if item in right), 0.0)


def ndcg_at(found: Sequence[str], right: set[str], k: int) -> float:
    gained = sum(1 / math.log2(place + 1) for place, item in enumerate(found[:k], 1) if item in right)
    best = sum(1 / math.log2(place + 1) for place in range(1, min(len(right), k) + 1))
    return gained / best if best else 0.0
