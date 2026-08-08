"""Shared text utilities for matching questions against the semantic layer."""

from __future__ import annotations

import re

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "by",
        "can",
        "come",
        "came",
        "did",
        "do",
        "does",
        "for",
        "from",
        "get",
        "give",
        "had",
        "has",
        "have",
        "how",
        "i",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "most",
        "much",
        "of",
        "on",
        "or",
        "our",
        "over",
        "per",
        "show",
        "that",
        "the",
        "their",
        "them",
        "they",
        "this",
        "through",
        "to",
        "us",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
        "s",
        "t",
    ]
)


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def content_tokens(text: str) -> set[str]:
    """Tokens that carry meaning — stopwords removed."""
    return {t for t in tokens(text) if t not in STOPWORDS and len(t) > 1}


def phrase_score(question: str, phrases: list[str]) -> int:
    """How strongly a question matches any of a set of names or synonyms.

    Multi-word phrase matches score higher than single tokens, so "average order
    value" beats a stray match on "order".
    """
    text = " ".join(tokens(question))
    words = set(text.split())
    best = 0
    for phrase in phrases:
        parts = tokens(phrase)
        if not parts:
            continue
        joined = " ".join(parts)
        if len(parts) > 1 and joined in text:
            best = max(best, len(parts) * 10)
        elif len(parts) == 1 and parts[0] in words:
            best = max(best, 10 if parts[0] not in STOPWORDS else 0)
    return best
