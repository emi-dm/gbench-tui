"""Minimal user configuration for gbench-tui (results directory & saved endpoint profiles)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from gbench.core.config import normalize_endpoint


def config_dir() -> Path:
    """Return the gbench-tui config directory (overridable via GBTUI_HOME)."""
    env = os.environ.get("GBTUI_HOME")
    base = Path(env).expanduser() if env else Path.home() / ".config" / "gbench-tui"
    base.mkdir(parents=True, exist_ok=True)
    return base


def default_results_dir() -> Path:
    """Default directory where gbench writes run results."""
    env = os.environ.get("GBTUI_RESULTS_DIR")
    if env:
        return Path(env).expanduser().resolve()
    return (Path.cwd() / "results").resolve()


@dataclass
class EndpointProfile:
    """A saved OpenAI-compatible endpoint profile for `--remote-endpoint`."""

    name: str
    base_url: str
    model: str = ""
    served_model_id: str = ""
    tokenizer: str = ""
    provider: str = ""  # e.g. ollama | docker-model-runner | llama-server | custom

    def normalized_url(self) -> str:
        return normalize_endpoint(self.base_url) or self.base_url.strip()

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EndpointProfile:
        return cls(
            name=str(data.get("name") or "").strip() or "endpoint",
            base_url=str(data.get("base_url") or "").strip(),
            model=str(data.get("model") or "").strip(),
            served_model_id=str(data.get("served_model_id") or "").strip(),
            tokenizer=str(data.get("tokenizer") or "").strip(),
            provider=str(data.get("provider") or "").strip(),
        )


@dataclass
class AppConfig:
    """Persisted gbench-tui preferences."""

    results_dir: str = ""
    endpoints: list[EndpointProfile] = field(default_factory=list)

    @property
    def resolved_results_dir(self) -> Path:
        if self.results_dir.strip():
            return Path(self.results_dir).expanduser().resolve()
        return default_results_dir()

    def upsert_endpoint(self, profile: EndpointProfile) -> None:
        profile.base_url = profile.normalized_url()
        for idx, existing in enumerate(self.endpoints):
            if existing.name == profile.name or (
                existing.normalized_url() == profile.base_url and existing.model == profile.model
            ):
                self.endpoints[idx] = profile
                return
        self.endpoints.append(profile)

    def remove_endpoint(self, name: str) -> bool:
        before = len(self.endpoints)
        self.endpoints = [ep for ep in self.endpoints if ep.name != name]
        return len(self.endpoints) < before

    def get_endpoint(self, name: str) -> EndpointProfile | None:
        for ep in self.endpoints:
            if ep.name == name:
                return ep
        return None


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> AppConfig:
    p = config_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AppConfig()
    if not isinstance(raw, dict):
        return AppConfig()
    eps = [
        EndpointProfile.from_dict(item)
        for item in (raw.get("endpoints") or [])
        if isinstance(item, dict) and item.get("base_url")
    ]
    return AppConfig(
        results_dir=str(raw.get("results_dir") or "").strip(),
        endpoints=eps,
    )


def save_config(cfg: AppConfig) -> Path:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "results_dir": cfg.results_dir,
        "endpoints": [asdict(ep) for ep in cfg.endpoints],
    }
    p.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return p
