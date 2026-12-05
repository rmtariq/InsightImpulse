"""Local multilingual embeddings. No external embedding API is called."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from jetia.config import DEFAULT_EMBEDDING_MODEL


def _token_bucket(token: str, buckets: int = 256) -> int:
    digest = hashlib.md5(token.encode("utf-8")).hexdigest()
    return int(digest, 16) % buckets


class HashingEncoder:
    """Deterministic stand-in used only by automated checks, never by the app UI."""

    name = "hashing-encoder-ujian"
    revision = "ujian"

    def __init__(self, buckets: int = 256):
        self.buckets = buckets

    def encode(self, texts: list[str]) -> np.ndarray:
        from jetia.textutil import tokens

        matrix = np.zeros((len(texts), self.buckets), dtype=np.float64)
        for row, text in enumerate(texts):
            for token in tokens(text):
                matrix[row, _token_bucket(token, self.buckets)] += 1.0
        return matrix


class LocalSentenceEncoder:
    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL, cache_dir: Path | None = None):
        self.name = model_name
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.revision = "belum-dimuat"
        self._model = None
        self.error = ""

    def load(self):
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            self.error = f"Pakej sentence-transformers tiada ({exc})."
            raise
        kwargs = {}
        if self.cache_dir:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            kwargs["cache_folder"] = str(self.cache_dir)
        self._model = SentenceTransformer(self.name, **kwargs)
        self.revision = _model_revision(self._model, self.name)
        return self._model

    def encode(self, texts: list[str]) -> np.ndarray:
        model = self.load()
        return np.asarray(
            model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
        )


def _model_revision(model, model_name: str) -> str:
    import sentence_transformers

    library = f"sentence-transformers-{sentence_transformers.__version__}"
    commit = _snapshot_commit(model, model_name)
    if commit:
        return f"{model_name}@{commit} ({library})"
    return f"{model_name} ({library})"


def _snapshot_commit(model, model_name: str) -> str:
    modules = getattr(model, "_modules", None)
    first = next(iter(modules.values())) if isinstance(modules, dict) and modules else None
    auto = getattr(first, "auto_model", None)
    config = getattr(auto, "config", None)
    name_or_path = str(getattr(config, "_name_or_path", "") or "")
    path = Path(name_or_path)
    if path.exists() and "snapshots" in path.parts:
        return path.parts[path.parts.index("snapshots") + 1]
    folder_name = "models--" + model_name.replace("/", "--")
    roots = [
        Path.home() / ".cache" / "huggingface" / "hub" / folder_name / "snapshots",
        Path.home() / ".cache" / "huggingface" / "hub" / ("models--" + model_name) / "snapshots",
    ]
    for root in roots:
        if not root.exists():
            continue
        snapshots = [item for item in root.iterdir() if item.is_dir()]
        if snapshots:
            latest = max(snapshots, key=lambda item: item.stat().st_mtime)
            return latest.name
    return ""
