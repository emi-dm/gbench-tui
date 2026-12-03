"""Tests for config persistence and local endpoint discovery (Ollama, Docker Model Runner, llama-server)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gbench.utils.endpoint import EndpointError

from gbtui import discovery
from gbtui.config import AppConfig, EndpointProfile, load_config, save_config


def test_config_roundtrip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path))
    cfg = AppConfig(results_dir=str(tmp_path / "res"))
    cfg.upsert_endpoint(
        EndpointProfile(
            name="ollama:gemma3",
            base_url="http://127.0.0.1:11434",
            model="gemma3:4b",
            served_model_id="gemma3:4b",
            provider="ollama",
        )
    )
    save_config(cfg)
    loaded = load_config()
    assert loaded.resolved_results_dir == (tmp_path / "res").resolve()
    assert len(loaded.endpoints) == 1
    assert loaded.endpoints[0].base_url == "http://127.0.0.1:11434/v1"
    assert loaded.remove_endpoint("ollama:gemma3") is True
    assert loaded.endpoints == []


def test_discover_local_primary_providers(monkeypatch) -> None:
    fake_servers: dict[str, list[dict[str, Any]]] = {
        "http://127.0.0.1:11434/v1": [{"id": "gemma3:4b", "max_model_len": 8192}],
        "http://127.0.0.1:12434/engines/v1": [{"id": "ai/gemma3:4B-Q4_K_M"}],
        "http://127.0.0.1:8080/v1": [{"id": "local-gguf", "max_model_len": 16384}],
    }

    def fake_list_served_models(url: str, timeout: float = 5.0, headers=None):
        if url in fake_servers:
            return fake_servers[url]
        raise EndpointError(f"unreachable: {url}")

    monkeypatch.setattr(discovery, "list_served_models", fake_list_served_models)
    monkeypatch.setattr(discovery, "_ollama_tags", lambda url, timeout: [])

    found = discovery.discover_local(include_secondary=False, timeout=0.5)
    providers = [ep.provider for ep in found]
    assert providers == ["ollama", "docker-model-runner", "llama-server"]
    assert found[0].models == ["gemma3:4b"]
    assert found[0].max_model_len == 8192
    assert found[1].base_url == "http://127.0.0.1:12434/engines/v1"
    assert found[2].models == ["local-gguf"]

    profiles = found[1].to_profiles()
    assert len(profiles) == 1
    assert profiles[0].provider == "docker-model-runner"
    assert profiles[0].model == "ai/gemma3:4B-Q4_K_M"
