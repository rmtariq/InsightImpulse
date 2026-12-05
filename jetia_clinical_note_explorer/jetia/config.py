"""Local configuration. Missing config.toml falls back to these defaults."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_ROOT.parent

DEFAULT_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


@dataclass
class Config:
    data_dir: Path
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    top_k: int = 5
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:7b"
    ollama_temperature: float = 0.0
    ollama_num_predict: int = 400
    ollama_timeout: float = 120.0
    allow_remote_llm: bool = False
    app_root: Path = field(default_factory=lambda: APP_ROOT)
    repo_root: Path = field(default_factory=lambda: REPO_ROOT)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jetia.sqlite"

    @property
    def inbox(self) -> Path:
        return self.app_root / "inbox"

    @property
    def embedding_cache(self) -> Path:
        return self.data_dir / "embeddings"


def load_config(app_root: Path | None = None) -> Config:
    root = Path(app_root) if app_root else APP_ROOT
    data_dir = root / "var"
    cfg = Config(data_dir=data_dir, app_root=root, repo_root=root.parent)
    path = root / "config.toml"
    if not path.exists():
        path = root / "config.example.toml"
    if not path.exists():
        data_dir.mkdir(parents=True, exist_ok=True)
        return cfg
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    app = raw.get("app", {})
    search = raw.get("search", {})
    ollama = raw.get("ollama", {})
    safety = raw.get("safety", {})
    if app.get("data_dir"):
        chosen = Path(app["data_dir"])
        cfg.data_dir = chosen if chosen.is_absolute() else root / chosen
    cfg.embedding_model = search.get("embedding_model", cfg.embedding_model)
    cfg.top_k = int(search.get("top_k", cfg.top_k))
    cfg.ollama_base_url = ollama.get("base_url", cfg.ollama_base_url)
    cfg.ollama_model = ollama.get("model", cfg.ollama_model)
    cfg.ollama_temperature = float(ollama.get("temperature", cfg.ollama_temperature))
    cfg.ollama_num_predict = int(ollama.get("num_predict", cfg.ollama_num_predict))
    cfg.ollama_timeout = float(ollama.get("timeout_seconds", cfg.ollama_timeout))
    cfg.allow_remote_llm = bool(safety.get("allow_remote_llm", False))
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.inbox.mkdir(parents=True, exist_ok=True)
    return cfg
