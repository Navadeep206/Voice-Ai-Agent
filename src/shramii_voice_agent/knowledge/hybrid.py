"""Semantic and lexical retrieval with a deterministic local fallback."""

from __future__ import annotations

from typing import Protocol

from shramii_voice_agent.knowledge.retrieval import (
    KnowledgeChunk,
    LocalKnowledgeIndex,
    RetrievalResult,
)


class TextEmbedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HybridKnowledgeIndex:
    """Rank local source chunks by Gemini cosine similarity and lexical overlap.

    Embeddings are cached for the life of this small index. If the embedding
    service fails, the existing deterministic local retriever remains available.
    """

    def __init__(
        self,
        chunks: list[KnowledgeChunk],
        *,
        document_embedder: TextEmbedder,
        query_embedder: TextEmbedder,
    ) -> None:
        self._chunks = tuple(chunks)
        self._lexical = LocalKnowledgeIndex(chunks)
        self._document_embedder = document_embedder
        self._query_embedder = query_embedder
        self._document_vectors: tuple[tuple[float, ...], ...] | None = None

    def retrieve(self, question: str) -> RetrievalResult | None:
        lexical_result = self._lexical.retrieve(question)
        if lexical_result is not None and lexical_result.score >= 0.75:
            return lexical_result
        try:
            vectors = self._document_vectors
            if vectors is None:
                documents = [f"{chunk.title}\n{chunk.text}" for chunk in self._chunks]
                vectors = tuple(tuple(vector) for vector in self._document_embedder.embed_documents(documents))
                if len(vectors) != len(self._chunks) or any(not vector for vector in vectors):
                    raise ValueError("embedding service returned an incomplete document index")
                self._document_vectors = vectors
            query_vector = tuple(self._query_embedder.embed_query(question))
            if not query_vector:
                raise ValueError("embedding service returned an empty query vector")
            semantic_scores = [self._cosine(query_vector, vector) for vector in vectors]
        except Exception:
            return lexical_result

        ranked = sorted(enumerate(semantic_scores), key=lambda item: item[1], reverse=True)
        best_index, best_semantic = ranked[0]
        second_semantic = ranked[1][1] if len(ranked) > 1 else -1.0
        if best_semantic < 0.55:
            return lexical_result
        if best_semantic - second_semantic < 0.015:
            return lexical_result

        lexical_scores = {
            id(result.chunk): result.score
            for result in [lexical_result]
            if result is not None
        }
        chunk = self._chunks[best_index]
        lexical_score = lexical_scores.get(id(chunk), 0.0)
        score = max(0.0, min(1.0, 0.75 * best_semantic + 0.25 * lexical_score))
        if lexical_result is not None and lexical_result.chunk == chunk:
            score = max(score, lexical_result.score)
        return RetrievalResult(chunk, score)

    @staticmethod
    def _cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
        if len(left) != len(right):
            raise ValueError("embedding vector dimensions do not match")
        left_norm = sum(value * value for value in left) ** 0.5
        right_norm = sum(value * value for value in right) ** 0.5
        if not left_norm or not right_norm:
            return 0.0
        return sum(a * b for a, b in zip(left, right, strict=True)) / (left_norm * right_norm)
