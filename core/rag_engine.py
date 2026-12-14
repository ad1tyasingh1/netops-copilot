"""Hybrid RAG Engine simulating Azure AI Search (BM25 + Dense Vector + RRF).

Combines sparse lexical scoring (BM25-style TF-IDF term overlap) with character/word
n-gram cosine similarity, fused via Reciprocal Rank Fusion (RRF), returning
grounded SOP chunks with deterministic citations.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


@dataclass
class RetrievedChunk:
    """A single cited SOP document returned by Hybrid Search."""

    doc_id: str
    title: str
    category: str
    sla_minutes: int
    escalation_team: str
    content: str
    rrf_score: float
    bm25_rank: int
    vector_rank: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "category": self.category,
            "sla_minutes": self.sla_minutes,
            "escalation_team": self.escalation_team,
            "content": self.content,
            "rrf_score": round(self.rrf_score, 4),
            "bm25_rank": self.bm25_rank,
            "vector_rank": self.vector_rank,
        }


class HybridSOPRetriever:
    """Hybrid BM25 + TF-IDF Cosine + Reciprocal Rank Fusion retriever."""

    def __init__(self, sop_path: Path) -> None:
        with sop_path.open("r", encoding="utf-8") as fh:
            self.docs: list[dict[str, Any]] = json.load(fh)

        self._corpus_texts = [
            f"{d['title']} {d['category']} {d['escalation_team']} {d['content']}"
            for d in self.docs
        ]
        self._tokenized_docs = [_tokenize(txt) for txt in self._corpus_texts]
        self._avg_dl = sum(len(t) for t in self._tokenized_docs) / max(len(self._tokenized_docs), 1)

        # Document frequency for BM25 IDF
        self._df: Counter[str] = Counter()
        for tokens in self._tokenized_docs:
            for tok in set(tokens):
                self._df[tok] += 1

        # Semantic proxy vector space (word + char_wb bi/trigrams)
        self._vectorizer = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        self._doc_matrix = self._vectorizer.fit_transform(self._corpus_texts)

    def _bm25_scores(self, query: str, k1: float = 1.5, b: float = 0.75) -> list[float]:
        q_tokens = _tokenize(query)
        n_docs = len(self.docs)
        scores: list[float] = []
        for tokens in self._tokenized_docs:
            tf = Counter(tokens)
            dl = len(tokens)
            score = 0.0
            for qt in q_tokens:
                if qt not in tf:
                    continue
                df = self._df[qt]
                idf = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)
                freq = tf[qt]
                denom = freq + k1 * (1.0 - b + b * (dl / max(self._avg_dl, 1.0)))
                score += idf * ((freq * (k1 + 1.0)) / max(denom, 1e-9))
            scores.append(score)
        return scores

    def search(self, query: str, top_k: int = 3, rrf_k: int = 60) -> list[RetrievedChunk]:
        """Run Hybrid BM25 + Vector search and fuse rankings with RRF."""
        if not self.docs:
            return []

        bm25 = self._bm25_scores(query)
        q_vec = self._vectorizer.transform([query])
        vec_sims = cosine_similarity(q_vec, self._doc_matrix).flatten().tolist()

        bm25_order = np.argsort(bm25)[::-1].tolist()
        vec_order = np.argsort(vec_sims)[::-1].tolist()

        bm25_rank_map = {idx: rank + 1 for rank, idx in enumerate(bm25_order)}
        vec_rank_map = {idx: rank + 1 for rank, idx in enumerate(vec_order)}

        fused: list[tuple[int, float]] = []
        for idx in range(len(self.docs)):
            rrf = 1.0 / (rrf_k + bm25_rank_map[idx]) + 1.0 / (rrf_k + vec_rank_map[idx])
            fused.append((idx, rrf))

        fused.sort(key=lambda item: item[1], reverse=True)

        results: list[RetrievedChunk] = []
        for idx, score in fused[:top_k]:
            doc = self.docs[idx]
            results.append(
                RetrievedChunk(
                    doc_id=doc["doc_id"],
                    title=doc["title"],
                    category=doc["category"],
                    sla_minutes=doc["sla_minutes"],
                    escalation_team=doc["escalation_team"],
                    content=doc["content"],
                    rrf_score=score,
                    bm25_rank=bm25_rank_map[idx],
                    vector_rank=vec_rank_map[idx],
                )
            )
        return results
