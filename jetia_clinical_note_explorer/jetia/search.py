"""Lexical and semantic retrieval. Scores are search scores, not clinical accuracy."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from jetia.textutil import apply_dictionary, casefold_ws

METHOD_LABELS = {
    "lexical_word": "A. Leksikal TF-IDF (perkataan)",
    "lexical_char": "A. Leksikal TF-IDF (n-gram aksara)",
    "semantic": "B. Semantik",
    "semantic_dict": "C. Semantik dengan kamus istilah",
}

SCORE_CAPTION = "Skor carian (persamaan kosinus). Bukan ketepatan klinikal."


@dataclass
class Hit:
    record_id: str
    original_text: str
    score: float
    rank: int


def _top(records: list[dict], scores: np.ndarray, k: int) -> list[Hit]:
    order = np.argsort(-scores)
    hits: list[Hit] = []
    for index in order:
        score = float(scores[index])
        if score <= 0:
            continue
        record = records[int(index)]
        hits.append(
            Hit(
                record_id=record["record_id"],
                original_text=record["original_text"],
                score=score,
                rank=len(hits) + 1,
            )
        )
        if len(hits) >= k:
            break
    return hits


class LexicalIndex:
    def __init__(self, records: list[dict], mode: str):
        self.records = records
        self.mode = mode
        self.build_ms = 0.0
        self.error = ""
        self.vectorizer = None
        self.matrix = None
        started = time.perf_counter()
        texts = [record.get("search_text") or "" for record in records]
        if not records or not any(texts):
            self.error = "Tiada nota dalam indeks."
            return
        if mode == "char":
            self.vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=1)
        else:
            self.vectorizer = TfidfVectorizer(
                analyzer="word",
                ngram_range=(1, 2),
                min_df=1,
                token_pattern=r"(?u)\b\w+\b",
            )
        try:
            self.matrix = self.vectorizer.fit_transform(texts)
        except ValueError as exc:
            self.error = f"Indeks leksikal gagal: {exc}"
        self.build_ms = (time.perf_counter() - started) * 1000

    def search(self, query: str, k: int = 5) -> tuple[list[Hit], float]:
        started = time.perf_counter()
        if self.error or self.vectorizer is None or self.matrix is None:
            return [], (time.perf_counter() - started) * 1000
        folded = casefold_ws(query)
        if not folded:
            return [], (time.perf_counter() - started) * 1000
        query_vec = self.vectorizer.transform([folded])
        scores = cosine_similarity(query_vec, self.matrix).ravel()
        hits = _top(self.records, scores, k)
        return hits, (time.perf_counter() - started) * 1000


class SemanticIndex:
    def __init__(self, records: list[dict], encoder, entries: list[tuple[str, str]] | None = None):
        self.records = records
        self.encoder = encoder
        self.entries = entries or []
        self.build_ms = 0.0
        self.error = ""
        self.matrix = None
        started = time.perf_counter()
        if not records:
            self.error = "Tiada nota dalam indeks."
            return
        texts = [
            apply_dictionary(record.get("search_text") or "", self.entries)
            if self.entries
            else (record.get("search_text") or "")
            for record in records
        ]
        try:
            self.matrix = np.asarray(encoder.encode(texts), dtype=np.float64)
        except Exception as exc:  # noqa: BLE001 — model download or runtime failure
            self.error = f"Indeks semantik gagal: {exc}"
            return
        norms = np.linalg.norm(self.matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        self.matrix = self.matrix / norms
        self.build_ms = (time.perf_counter() - started) * 1000

    def search(self, query: str, k: int = 5) -> tuple[list[Hit], float]:
        started = time.perf_counter()
        if self.error or self.matrix is None:
            return [], (time.perf_counter() - started) * 1000
        prepared = apply_dictionary(query, self.entries) if self.entries else casefold_ws(query)
        if not prepared:
            return [], (time.perf_counter() - started) * 1000
        try:
            query_vec = np.asarray(self.encoder.encode([prepared]), dtype=np.float64)[0]
        except Exception as exc:  # noqa: BLE001
            self.error = f"Pertanyaan semantik gagal: {exc}"
            return [], (time.perf_counter() - started) * 1000
        norm = np.linalg.norm(query_vec)
        if norm == 0:
            return [], (time.perf_counter() - started) * 1000
        query_vec = query_vec / norm
        scores = self.matrix @ query_vec
        hits = _top(self.records, scores, k)
        return hits, (time.perf_counter() - started) * 1000


def index_documents(records: list[dict]) -> str:
    """Corpus actually searched. Expert labels must never be appended here."""
    return "\n".join(record.get("original_text") or "" for record in records)
