"""Semantic and lexical retrieval with a deterministic local fallback."""

from __future__ import annotations

from math import isfinite
from typing import Protocol

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import InMemoryVectorStore

from shramii_voice_agent.knowledge.retrieval import (
    KnowledgeChunk,
    LocalKnowledgeIndex,
    RetrievalResult,
)


class TextEmbedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class _SplitTaskEmbeddings(Embeddings):
    """Adapt separate document/query embedding tasks to LangChain's vector store."""

    def __init__(
        self,
        document_embedder: TextEmbedder,
        query_embedder: TextEmbedder,
    ) -> None:
        self._document_embedder = document_embedder
        self._query_embedder = query_embedder

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._document_embedder.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._query_embedder.embed_query(text)


class HybridKnowledgeIndex:
    """Rank local source chunks by Gemini cosine similarity and lexical overlap.

    Source chunks are indexed in LangChain's in-memory vector store. If the
    embedding service fails, the deterministic local retriever remains available.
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
        self._vector_store = InMemoryVectorStore(
            _SplitTaskEmbeddings(document_embedder, query_embedder)
        )
        self._vector_store_ready = False

    @property
    def vector_index_ready(self) -> bool:
        """Whether source passages have been embedded into the vector store."""
        return self._vector_store_ready

    def retrieve(self, question: str) -> RetrievalResult | None:
        lexical_result = self._lexical.retrieve(question)
        if lexical_result is not None and lexical_result.score >= 0.75:
            return lexical_result
        try:
            if not self._vector_store_ready:
                documents = [f"{chunk.title}\n{chunk.text}" for chunk in self._chunks]
                self._vector_store.add_documents(
                    [
                        Document(
                            page_content=text,
                            metadata={"chunk_index": index},
                            id=f"knowledge-chunk-{index}",
                        )
                        for index, text in enumerate(documents)
                    ]
                )
                self._vector_store_ready = True
            query_vector = self._vector_store.embedding.embed_query(question)
            if not query_vector:
                raise ValueError("embedding service returned an empty query vector")
            vector_matches = self._vector_store.similarity_search_with_score_by_vector(
                query_vector, k=min(2, len(self._chunks))
            )
            if not vector_matches:
                return lexical_result
        except Exception:
            return lexical_result

        best_document, best_semantic = vector_matches[0]
        best_index = int(best_document.metadata["chunk_index"])
        second_semantic = vector_matches[1][1] if len(vector_matches) > 1 else -1.0
        if not isfinite(best_semantic) or not isfinite(second_semantic):
            return lexical_result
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
