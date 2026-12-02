"""Your word list: names and terms that should always come out spelled your way.

Each line of dictionary.txt is either a term ("GoHighLevel") or a term with the ways it
gets heard ("Acme Labs = acne labs, act me labs"). Spoken variants are
also guessed from the term itself: GoHighLevel -> "go high level", NASA -> "n a s a".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
SEP = r"[\s,.\-]*"  # what the speech model or cleanup may put between the words


def _tokens(phrase: str) -> list[str]:
    return [t for t in re.split(r"[\s\-_.]+", phrase) if t]


def guess_variants(term: str) -> set[str]:
    """Ways a term might come back from speech recognition."""
    variants = {term}
    split_words: list[str] = []
    spelled: list[str] = []
    for tok in _tokens(term):
        parts = CAMEL.sub(" ", tok).split()
        split_words.extend(parts)
        for p in parts:
            if p.isupper() and 2 <= len(p) <= 5:
                spelled.extend(list(p))
            else:
                spelled.append(p)
    variants.add(" ".join(split_words))
    variants.add(" ".join(spelled))
    return {v for v in variants if v}


@dataclass
class Entry:
    term: str
    pattern: re.Pattern[str]


class Dictionary:
    def __init__(self, entries: list[tuple[str, set[str]]] | None = None) -> None:
        self.entries: list[Entry] = []
        for term, variants in entries or []:
            alts = sorted(variants | guess_variants(term), key=len, reverse=True)
            body = "|".join(SEP.join(re.escape(t) for t in _tokens(v)) for v in alts)
            self.entries.append(Entry(term, re.compile(rf"(?i)(?<![\w])(?:{body})(?![\w])")))

    @property
    def terms(self) -> list[str]:
        return [e.term for e in self.entries]

    def apply(self, text: str) -> str:
        for e in self.entries:
            text = e.pattern.sub(e.term, text)
        return text

    @classmethod
    def parse(cls, text: str) -> Dictionary:
        entries: list[tuple[str, set[str]]] = []
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            term, _, heard = line.partition("=")
            term = term.strip()
            variants = {v.strip() for v in heard.split(",") if v.strip()}
            if term:
                entries.append((term, variants))
        return cls(entries)

    @classmethod
    def load(cls, path: Path) -> Dictionary:
        try:
            return cls.parse(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return cls()
