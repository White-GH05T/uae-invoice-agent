"""Policy search in English and Arabic, with no outside service.

Two rankings are combined with reciprocal rank fusion: BM25 over words, which is precise, and cosine
similarity over character trigrams, which forgives spelling and Arabic word endings. For fourteen short
sections this is enough; docs/DECISIONS.md says when to move to embeddings and a vector database.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

_STOP_WORDS = (
    "a an and are as at be by can do does for from has have how i if in is it its me my no not of on or our "
    "should that the their them they this to us was we what when where which who why will with you your "
    "في من على عن إلى ما هل هو هي هذا هذه ذلك مع أو إذا كان متى كيف كم لا أن إن لم لن قد كل أي أنا نحن ماذا"
)


@dataclass(frozen=True)
class Section:
    id: str
    lang: str
    title: str
    text: str


@dataclass(frozen=True)
class Hit:
    section: Section
    score: float  # fused rank score, only for ordering
    similarity: float  # character trigram similarity with the question, 0 to 1


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", text)  # Arabic vowels and stretching
    return text.translate(str.maketrans("أإآىةؤئ", "ااايهوي"))


_STOP = frozenset(normalize(_STOP_WORDS).split())


def _stem(word: str) -> str:
    if re.search(r"[\u0600-\u06ff]", word):
        word = re.sub(r"^(?:وال|بال|كال|فال|لل|ال)(?=..)", "", word)
        return re.sub(r"(?<=...)(?:ات|ون|ين|ها|هم|نا|ه|ي)$", "", word)
    for suffix in ("ies", "ing", "ed", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"\w+", normalize(text)) if w not in _STOP]


def _trigrams(text: str) -> Counter[str]:
    joined = " ".join(words(text))
    return Counter(joined[i : i + 3] for i in range(len(joined) - 2))


class PolicySearch:
    def __init__(self, sections: list[Section]) -> None:
        self.sections = sections
        self._words = [Counter(words(f"{s.title} {s.title} {s.text}")) for s in sections]
        self._lengths = [sum(c.values()) for c in self._words]
        self._average = sum(self._lengths) / max(1, len(sections))
        self._df = Counter(w for c in self._words for w in c)
        grams = [_trigrams(f"{s.title} {s.text}") for s in sections]
        self._gram_df = Counter(g for c in grams for g in c)
        self._vectors = [self._weigh(c) for c in grams]

    def _idf(self, df: int) -> float:
        return math.log(1 + (len(self.sections) - df + 0.5) / (df + 0.5))

    def _weigh(self, grams: Counter[str]) -> dict[str, float]:
        vector = {g: (1 + math.log(n)) * self._idf(self._gram_df[g]) for g, n in grams.items()}
        size = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        return {g: v / size for g, v in vector.items()}

    def by_words(self, query: str) -> list[tuple[int, float]]:
        scores = []
        for i, counts in enumerate(self._words):
            score = 0.0
            for w in set(words(query)):
                if tf := counts.get(w, 0):
                    norm = tf + 1.5 * (0.25 + 0.75 * self._lengths[i] / self._average)
                    score += self._idf(self._df[w]) * tf * 2.5 / norm
            if score:
                scores.append((i, score))
        return sorted(scores, key=lambda x: -x[1])

    def by_trigrams(self, query: str) -> list[tuple[int, float]]:
        vector = self._weigh(_trigrams(query))
        scores = [(i, sum(v * d.get(g, 0.0) for g, v in vector.items())) for i, d in enumerate(self._vectors)]
        return sorted([s for s in scores if s[1] > 0.02], key=lambda x: -x[1])

    def search(self, query: str, limit: int = 3, method: str = "combined") -> list[Hit]:
        """Sections in the question's language, best first."""
        lang = "ar" if re.search(r"[\u0600-\u06ff]", query) else "en"
        rankings = {
            "words": [self.by_words(query)],
            "trigrams": [self.by_trigrams(query)],
            "combined": [self.by_words(query), self.by_trigrams(query)],
        }[method]
        fused: Counter[int] = Counter()
        for ranking in rankings:
            same = [i for i, _ in ranking if self.sections[i].lang == lang]
            for rank, i in enumerate(same):
                fused[i] += 1 / (60 + rank)
        similarity = dict(self.by_trigrams(query))
        return [Hit(self.sections[i], score, similarity.get(i, 0.0)) for i, score in fused.most_common(limit)]


def parse_policy(text: str, lang: str) -> list[Section]:
    parts = re.split(r"^## (AP-\d+) (.+)$", text, flags=re.MULTILINE)[1:]
    return [
        Section(parts[i], lang, parts[i + 1].strip(), " ".join(parts[i + 2].split())) for i in range(0, len(parts), 3)
    ]


@lru_cache
def default_search() -> PolicySearch:
    data = resources.files("invoice_agent") / "data"
    sections = []
    for lang in ("en", "ar"):
        sections += parse_policy((data / f"policy.{lang}.md").read_text("utf-8"), lang)
    return PolicySearch(sections)
