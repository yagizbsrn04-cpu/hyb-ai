"""Numbered evidence, and checks that citations in an answer point at evidence that exists."""
import re
from typing import Any

_REF = re.compile(r"\[(\d{1,3}(?:\s*,\s*\d{1,3})*)\](?!\()")


class SourceBook:
    """One numbering for a whole task, so a citation keeps its number from the step to the final answer."""

    def __init__(self, items: list[dict[str, Any]] | None = None):
        self.items: dict[int, dict[str, Any]] = {i["n"]: i for i in items or []}

    @staticmethod
    def _key(c: dict[str, Any]) -> tuple[Any, ...]:
        if c["type"] == "web":
            return ("web", c["url"])
        return ("file", c["file_id"], c.get("page"), c.get("label"), c.get("start_ms"), c.get("quote", "")[:80])

    def add(self, citation: dict[str, Any]) -> int:
        key = self._key(citation)
        for n, c in self.items.items():
            if self._key(c) == key:
                if len(citation.get("quote", "")) > len(c.get("quote", "")):
                    c["quote"] = citation["quote"]
                return n
        n = max(self.items, default=0) + 1
        self.items[n] = {**citation, "n": n}
        return n


class StepSources(SourceBook):
    """One step's view of the task's book. Steps run at the same time, so each keeps track of its own finds."""

    def __init__(self, shared: SourceBook):
        self.items = shared.items
        self.mine: set[int] = set()

    def add(self, citation: dict[str, Any]) -> int:
        n = super().add(citation)
        self.mine.add(n)
        return n


def refs(text: str) -> list[int]:
    out = [int(n) for m in _REF.finditer(text) for n in m.group(1).split(",")]
    return list(dict.fromkeys(out))


def verify(text: str, book: SourceBook) -> tuple[str, list[dict[str, Any]], list[int]]:
    """Remove citation numbers that match no evidence. Returns the text, the used sources and the removed numbers."""
    bad = [n for n in refs(text) if n not in book.items]

    def fix(m: re.Match[str]) -> str:
        good = [n for n in (int(x) for x in m.group(1).split(",")) if n in book.items]
        return "".join(f"[{n}]" for n in good)
    # Array-like text such as [0, 1] in an answer with no sources at all is not a citation.
    if not book.items:
        return text, [], []
    clean = _REF.sub(fix, text)
    return clean, [book.items[n] for n in refs(clean)], bad
