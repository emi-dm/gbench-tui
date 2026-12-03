"""Local OpenAI-compatible model endpoint discovery (Ollama, Docker Model Runner, llama-server).

Uses `gbench.utils.endpoint` for `/v1/models` listing and endpoint verification so discovery
matches how `gbench --remote-endpoint` itself connects to and validates endpoints.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

from gbench.core.config import normalize_endpoint
from gbench.utils.endpoint import (
    EndpointError,
    list_served_models,
    verify_endpoint_functional,
)

from .config import EndpointProfile


@dataclass(frozen=True)
class ProviderTarget:
    provider: str
    label: str
    urls: tuple[str, ...]
    ollama_tags_url: str = ""


# Primary providers requested by the user + common secondary OpenAI-compatible local servers.
PRIMARY_TARGETS: tuple[ProviderTarget, ...] = (
    ProviderTarget(
        provider="ollama",
        label="Ollama",
        urls=("http://127.0.0.1:11434/v1",),
        ollama_tags_url="http://127.0.0.1:11434/api/tags",
    ),
    ProviderTarget(
        provider="docker-model-runner",
        label="Docker Model Runner",
        urls=(
            "http://127.0.0.1:12434/engines/v1",
            "http://127.0.0.1:12434/engines/llama.cpp/v1",
        ),
    ),
    ProviderTarget(
        provider="llama-server",
        label="llama-server (8080)",
        urls=("http://127.0.0.1:8080/v1",),
    ),
    ProviderTarget(
        provider="llama-server",
        label="llama-server (8081)",
        urls=("http://127.0.0.1:8081/v1",),
    ),
)

SECONDARY_TARGETS: tuple[ProviderTarget, ...] = (
    ProviderTarget(
        provider="lm-studio",
        label="LM Studio (1234)",
        urls=("http://127.0.0.1:1234/v1",),
    ),
    ProviderTarget(
        provider="vllm",
        label="vLLM (8000)",
        urls=("http://127.0.0.1:8000/v1",),
    ),
)


@dataclass
class DiscoveredEndpoint:
    provider: str
    label: str
    base_url: str
    models: list[str] = field(default_factory=list)
    latency_ms: int = 0
    max_model_len: int | None = None
    ok: bool = True
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_profiles(self) -> list[EndpointProfile]:
        """Build one EndpointProfile per discovered model (or one generic profile if list is empty)."""
        if not self.models:
            return [
                EndpointProfile(
                    name=self.provider,
                    base_url=self.base_url,
                    provider=self.provider,
                )
            ]
        out: list[EndpointProfile] = []
        for mid in self.models:
            short = mid.split("/")[-1]
            out.append(
                EndpointProfile(
                    name=f"{self.provider}:{short}",
                    base_url=self.base_url,
                    model=mid,
                    served_model_id=mid,
                    provider=self.provider,
                )
            )
        return out


def _ollama_tags(url: str, timeout: float) -> list[str]:
    """Query Ollama's native `/api/tags` as a fallback when `/v1/models` returns empty."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return []
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, OSError, ValueError):
        return []
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        return []
    return [str(m["name"]) for m in models if isinstance(m, dict) and m.get("name")]


def probe_endpoint(
    base_url: str,
    *,
    provider: str = "custom",
    label: str = "",
    timeout: float = 1.5,
    ollama_tags_url: str = "",
) -> DiscoveredEndpoint:
    """Probe a single OpenAI-compatible endpoint using gbench's own endpoint utilities."""
    norm_url = normalize_endpoint(base_url) or base_url.strip()
    t0 = time.monotonic()
    try:
        entries = list_served_models(norm_url, timeout=timeout)
        latency_ms = int((time.monotonic() - t0) * 1000)
        models = [str(m["id"]) for m in entries if m.get("id")]
        max_len: int | None = None
        for m in entries:
            if m.get("max_model_len") is not None:
                try:
                    max_len = int(m["max_model_len"])
                    break
                except (TypeError, ValueError):
                    pass
        if not models and ollama_tags_url:
            models = _ollama_tags(ollama_tags_url, timeout=timeout)
        return DiscoveredEndpoint(
            provider=provider,
            label=label or provider,
            base_url=norm_url,
            models=models,
            latency_ms=latency_ms,
            max_model_len=max_len,
            ok=True,
            detail=f"{len(models)} model(s)" if models else "reachable (no models listed)",
        )
    except EndpointError as exc:
        if ollama_tags_url:
            tags = _ollama_tags(ollama_tags_url, timeout=timeout)
            if tags:
                latency_ms = int((time.monotonic() - t0) * 1000)
                return DiscoveredEndpoint(
                    provider=provider,
                    label=label or provider,
                    base_url=norm_url,
                    models=tags,
                    latency_ms=latency_ms,
                    ok=True,
                    detail=f"{len(tags)} model(s) via /api/tags",
                )
        return DiscoveredEndpoint(
            provider=provider,
            label=label or provider,
            base_url=norm_url,
            models=[],
            latency_ms=int((time.monotonic() - t0) * 1000),
            ok=False,
            detail=str(exc),
        )


def verify_endpoint(base_url: str, *, model_id: str | None = None, timeout: int = 5) -> dict[str, Any]:
    """Verify an endpoint directly with `gbench.utils.endpoint.verify_endpoint_functional`."""
    ok, msg, max_len = verify_endpoint_functional(base_url, timeout=timeout, model_id=model_id)
    return {
        "ok": ok,
        "message": msg,
        "max_model_len": max_len,
        "base_url": normalize_endpoint(base_url) or base_url,
    }


def discover_local(
    *,
    include_secondary: bool = True,
    timeout: float = 1.0,
) -> list[DiscoveredEndpoint]:
    """Discover reachable local Ollama, Docker Model Runner, and llama-server endpoints."""
    targets = PRIMARY_TARGETS + (SECONDARY_TARGETS if include_secondary else ())
    found: list[DiscoveredEndpoint] = []
    for target in targets:
        for url in target.urls:
            res = probe_endpoint(
                url,
                provider=target.provider,
                label=target.label,
                timeout=timeout,
                ollama_tags_url=target.ollama_tags_url,
            )
            if res.ok:
                found.append(res)
                break  # First working URL for this provider target wins
    return found
