"""Small extractive retriever for the project's local FAQ and price list."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class KnowledgeChunk:
    source_id: str
    title: str
    text: str
    requires_human_handoff: bool = False


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    chunk: KnowledgeChunk
    score: float


class KnowledgeRetriever(Protocol):
    """Interface used by the FAQ agent; future vector retrieval can implement it."""

    def retrieve(self, question: str) -> RetrievalResult | None:
        """Return the best supported source passage, if one matches."""


class LocalKnowledgeIndex:
    """Load heading-based Markdown passages and rank by normalized token overlap."""

    _STOP_WORDS = {
        "a", "an", "and", "are", "can", "do", "does", "for", "how", "i",
        "in", "is", "it", "me", "my", "of", "the", "to", "what", "when",
        "where", "who", "will", "with", "you", "your",
        "क्या", "मैं", "मेरा", "मेरी", "मेरे", "अपनी", "अपना", "है", "हैं",
        "हूँ", "हो", "कर", "करूँ", "सकता", "सकती", "सकते", "कब", "कौन",
        "सा", "से", "में", "का", "की", "के", "लिए", "बताएं", "बताइए",
    }
    _SYNONYMS = {
        "amount": "price", "charges": "price", "cost": "price", "costs": "price",
        "fee": "price", "fees": "price", "price": "price", "prices": "price",
        "rate": "price", "rates": "price", "repair": "service", "repairs": "service",
        "service": "service", "services": "service", "appointment": "visit",
        "appointments": "visit", "visit": "visit", "visits": "visit",
        "available": "slot", "availability": "slot", "free": "slot", "slot": "slot",
        "slots": "slot", "time": "slot", "times": "slot",
        "reschedule": "reschedule", "rescheduling": "reschedule", "cancel": "cancel",
        "cancellation": "cancel",
        "कीमत": "price", "दाम": "price", "मूल्य": "price", "शुल्क": "price",
        "चार्ज": "price", "अपॉइंटमेंट": "visit", "मुलाकात": "visit",
        "विज़िट": "visit", "विजिट": "visit", "सेवा": "service",
        "मरम्मत": "service", "समय": "slot", "उपलब्ध": "slot",
        "रद्द": "cancel", "कैंसिल": "cancel", "निरस्त": "cancel",
        "बदलें": "reschedule", "बदलना": "reschedule", "बदलवाना": "reschedule",
        "बदल": "reschedule", "रीशेड्यूल": "reschedule",
    }

    def __init__(self, chunks: list[KnowledgeChunk]) -> None:
        if not chunks:
            raise ValueError("knowledge index requires at least one source passage")
        source_keys = [(chunk.source_id, chunk.title) for chunk in chunks]
        if len(source_keys) != len(set(source_keys)):
            raise ValueError("knowledge source headings must be unique per source")
        if any(not chunk.text.strip() for chunk in chunks):
            raise ValueError("knowledge passages cannot be blank")
        self._chunks = tuple(chunks)
        self._chunk_terms = tuple(
            frozenset(self._terms(f"{chunk.title} {chunk.text}")) for chunk in self._chunks
        )

    @property
    def chunks(self) -> tuple[KnowledgeChunk, ...]:
        """Return the immutable source passages used by this local index."""
        return self._chunks

    @classmethod
    def from_files(cls, paths: list[Path]) -> LocalKnowledgeIndex:
        """Read Markdown headings as passage boundaries; fail clearly if absent."""
        chunks: list[KnowledgeChunk] = []
        for path in paths:
            text = path.read_text(encoding="utf-8")
            chunks.extend(cls._parse_markdown(path.stem, text))
        return cls(chunks)

    @staticmethod
    def _parse_markdown(source_id: str, text: str) -> list[KnowledgeChunk]:
        chunks: list[KnowledgeChunk] = []
        title: str | None = None
        body: list[str] = []
        for line in text.splitlines():
            heading = re.match(r"^#{1,3}\s+(.+?)\s*$", line)
            if heading:
                if title is not None and " ".join(body).strip():
                    chunks.append(LocalKnowledgeIndex._make_chunk(source_id, title, body))
                title = heading.group(1).strip()
                body = []
            elif title is not None and line.strip():
                body.append(line.strip())
        if title is not None and " ".join(body).strip():
            chunks.append(LocalKnowledgeIndex._make_chunk(source_id, title, body))
        if not chunks:
            raise ValueError(f"knowledge file {source_id!r} has no non-empty Markdown sections")
        return chunks

    @staticmethod
    def _make_chunk(source_id: str, title: str, body: list[str]) -> KnowledgeChunk:
        marker = "<!-- requires-human-handoff -->"
        requires_handoff = marker in body
        text = " ".join(line for line in body if line != marker).strip()
        return KnowledgeChunk(source_id, title, text, requires_handoff)

    def retrieve(self, question: str) -> RetrievalResult | None:
        query_terms = self._terms(question)
        if not query_terms:
            return None
        ranked: list[RetrievalResult] = []
        for chunk, source_terms in zip(self._chunks, self._chunk_terms, strict=True):
            overlap = query_terms & source_terms
            score = len(overlap) / len(query_terms)
            if score:
                ranked.append(RetrievalResult(chunk, score))
        if not ranked:
            return None
        ranked.sort(key=lambda result: result.score, reverse=True)
        if len(ranked) > 1 and ranked[0].score == ranked[1].score:
            return None
        return ranked[0]

    @classmethod
    def _terms(cls, text: str) -> set[str]:
        words = re.findall(r"[a-z0-9]+|[\u0900-\u097f]+", text.casefold())
        terms: set[str] = set()
        for word in words:
            if word in cls._STOP_WORDS:
                continue
            normalized = cls._SYNONYMS.get(word, word)
            terms.add(normalized)
        return terms
