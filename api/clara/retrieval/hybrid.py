"""Hybrid retrieval over the semantic layer.

Two scorers fused by reciprocal rank:

* **Lexical (BM25).** Catches the exact vocabulary a business user types —
  "AOV", "refund rate" — which is most of the traffic.
* **Character-trigram cosine.** Catches morphology and near-misses that token
  matching drops: "refunds"/"refunded", "channel"/"channels", light typos.

The corpus is the semantic layer itself: about twenty-five documents. That is
why this runs in-process rather than in pgvector — standing up a vector store
and a 2.5GB sentence encoder to rank twenty-five short documents would be
machinery without benefit. `Retriever` is an interface, so a dense index and a
cross-encoder reranker drop in unchanged when the layer grows.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from clara.semantic.registry import SemanticLayer

Kind = Literal["metric", "dimension", "verified_query"]


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _trigrams(text: str) -> Counter[str]:
    cleaned = f"  {re.sub(r'[^a-z0-9]+', ' ', text.lower()).strip()}  "
    return Counter(cleaned[i : i + 3] for i in range(len(cleaned) - 2))


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    shared = set(a) & set(b)
    numerator = sum(a[t] * b[t] for t in shared)
    denominator = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(
        sum(v * v for v in b.values())
    )
    return numerator / denominator if denominator else 0.0


@dataclass
class Document:
    name: str
    kind: Kind
    label: str
    text: str
    tokens: list[str] = field(default_factory=list)
    trigrams: Counter[str] = field(default_factory=Counter)


@dataclass
class Hit:
    document: Document
    score: float


class Retriever:
    """In-process hybrid index over the semantic layer."""

    K1 = 1.5
    B = 0.75

    def __init__(self, layer: SemanticLayer) -> None:
        self.layer = layer
        self.documents = self._build(layer)
        self._document_frequency: Counter[str] = Counter()
        for document in self.documents:
            for token in set(document.tokens):
                self._document_frequency[token] += 1
        lengths = [len(d.tokens) for d in self.documents] or [1]
        self._average_length = sum(lengths) / len(lengths)

    @staticmethod
    def _build(layer: SemanticLayer) -> list[Document]:
        documents: list[Document] = []

        def add(name: str, kind: Kind, label: str, parts: list[str]) -> None:
            text = " ".join(p for p in parts if p)
            documents.append(
                Document(
                    name=name,
                    kind=kind,
                    label=label,
                    text=text,
                    tokens=_tokens(text),
                    trigrams=_trigrams(text),
                )
            )

        for name, metric in layer.metrics.items():
            add(
                name,
                "metric",
                metric.label,
                [name.replace("_", " "), metric.label, *metric.synonyms, metric.description],
            )
        for name, dimension in layer.dimensions.items():
            add(
                name,
                "dimension",
                dimension.label,
                [
                    name.replace("_", " "),
                    dimension.label,
                    *dimension.synonyms,
                    dimension.description,
                    *dimension.values,
                ],
            )
        for index, verified in enumerate(layer.verified_queries):
            add(
                f"verified_{index}",
                "verified_query",
                verified.question,
                [verified.question, *verified.question_variants],
            )
        return documents

    # -- scoring -----------------------------------------------------------

    def _bm25(self, query_tokens: list[str], document: Document) -> float:
        if not document.tokens:
            return 0.0
        counts = Counter(document.tokens)
        total = len(self.documents)
        score = 0.0
        for token in query_tokens:
            frequency = counts.get(token, 0)
            if not frequency:
                continue
            df = self._document_frequency.get(token, 0)
            idf = math.log(1 + (total - df + 0.5) / (df + 0.5))
            norm = 1 - self.B + self.B * len(document.tokens) / self._average_length
            score += idf * (frequency * (self.K1 + 1)) / (frequency + self.K1 * norm)
        return score

    def search(self, question: str, kind: Kind | None = None, top_k: int = 8) -> list[Hit]:
        query_tokens = _tokens(question)
        query_trigrams = _trigrams(question)
        pool = [d for d in self.documents if kind is None or d.kind == kind]
        if not pool:
            return []

        lexical = sorted(pool, key=lambda d: self._bm25(query_tokens, d), reverse=True)
        semantic = sorted(pool, key=lambda d: _cosine(query_trigrams, d.trigrams), reverse=True)

        # Reciprocal rank fusion: robust to the two scorers being on different
        # scales, which they are.
        fused: dict[str, float] = {}
        for ranking in (lexical, semantic):
            for rank, document in enumerate(ranking):
                fused[document.name] = fused.get(document.name, 0.0) + 1.0 / (60 + rank + 1)

        by_name = {d.name: d for d in pool}
        best = max(fused.values()) or 1.0
        hits = [
            Hit(document=by_name[name], score=round(value / best, 4))
            for name, value in fused.items()
        ]
        hits.sort(key=lambda h: h.score, reverse=True)
        return hits[:top_k]

    def best_score(self, question: str) -> float:
        hits = self.search(question, top_k=1)
        return hits[0].score if hits else 0.0

    def match_verified(self, question: str, threshold: float) -> tuple[int, float] | None:
        """A verified query matches only on very high similarity.

        The bar is deliberately high: bypassing the planner means asserting that
        a human already approved the answer to *this* question, and a loose match
        would put someone's name on a number they never saw.
        """
        best_index: int | None = None
        best_similarity = 0.0
        query_trigrams = _trigrams(question)

        for index, verified in enumerate(self.layer.verified_queries):
            for candidate in [verified.question, *verified.question_variants]:
                similarity = _cosine(query_trigrams, _trigrams(candidate))
                if similarity > best_similarity:
                    best_similarity, best_index = similarity, index

        if best_index is not None and best_similarity >= threshold:
            return best_index, round(best_similarity, 4)
        return None

    def unmatched_terms(self, question: str) -> list[str]:
        """Content words the semantic layer has never heard of.

        Feeds a confidence penalty: a question full of vocabulary that appears
        nowhere in any definition is probably about something not modelled.
        """
        stop = {
            "what",
            "was",
            "were",
            "is",
            "are",
            "the",
            "a",
            "an",
            "of",
            "in",
            "on",
            "for",
            "by",
            "to",
            "and",
            "or",
            "our",
            "we",
            "how",
            "much",
            "many",
            "show",
            "me",
            "give",
            "get",
            "did",
            "do",
            "does",
            "last",
            "this",
            "that",
            "with",
            "from",
            "per",
            "each",
            "over",
            "time",
            "top",
            "best",
            "worst",
            "most",
            "least",
            "all",
            "which",
            "when",
            "s",
            "vs",
            "versus",
        }
        vocabulary = {t for d in self.documents for t in d.tokens}
        return [
            token
            for token in _tokens(question)
            if token not in stop and token not in vocabulary and not token.isdigit()
        ]
