"""Tests for local server auto-discovery (Ollama, Docker Model Runner, llama-server) and LoRA llama-server commands."""
from __future__ import annotations

from pathlib import Path

from gbench.utils.endpoint import EndpointError

from gbtui import config, servers


def test_discover_local_ollama_dmr_llama(monkeypatch) -> None:
    fake = {
        "http://127.0.0.1:11434/v1": [{"id": "gemma3:4b", "max_model_len": 8192}],
        "http://127.0.0.1:12434/engines/v1": [{"id": "ai/gemma3:4B-Q4_K_M"}],
        "http://127.0.0.1:8080/v1": [{"id": "local-gguf"}],
    }

    def fake_list(url: str, timeout: float = 5.0, headers=None):
        if url in fake:
            return fake[url]
        raise EndpointError(f"down: {url}")

    monkeypatch.setattr(servers, "list_served_models", fake_list)
    monkeypatch.setattr(servers, "_ollama_tags", lambda timeout=1.5: [])

    found = servers.discover_local(timeout=0.5)
    kinds = [f["kind"] for f in found]
    assert "ollama" in kinds
    assert "docker-model-runner" in kinds
    assert "llama-server" in kinds
    dmr = next(f for f in found if f["kind"] == "docker-model-runner")
    assert dmr["provider"] == "Docker Model Runner"
    assert dmr["models"] == ["ai/gemma3:4B-Q4_K_M"]


def test_llama_cmd_with_lora_and_scale() -> None:
    ep1 = config.Endpoint(name="m1", gguf="/models/base.gguf", lora="/loras/a.gguf", lora_scale=1.0)
    cmd1 = servers.llama_cmd(ep1)
    assert "--lora" in cmd1
    assert "/loras/a.gguf" in cmd1

    ep2 = config.Endpoint(name="m2", gguf="/models/base.gguf", lora="/loras/a.gguf", lora_scale=0.65)
    cmd2 = servers.llama_cmd(ep2)
    assert "--lora-scaled" in cmd2
    assert "0.65" in cmd2


def test_config_save_and_load(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("GBTUI_HOME", str(tmp_path))
    s = config.Settings(
        endpoints=[config.Endpoint(name="dmr-gemma", base_url="http://127.0.0.1:12434/engines/v1", model="ai/gemma3")],
        active="dmr-gemma",
        theme="antigravity",
    )
    config.save(s)
    loaded = config.load()
    assert loaded.theme == "antigravity"
    assert loaded.active == "dmr-gemma"
    assert loaded.endpoints[0].base_url == "http://127.0.0.1:12434/engines/v1"


def test_merge_discovered_endpoints_and_provider_summary() -> None:
    s = config.Settings(endpoints=[
        config.Endpoint(name="local-gguf", base_url="http://127.0.0.1:8080/v1", gguf="/tmp/m.gguf", provider="llama.cpp"),
    ])
    found = [
        {"kind": "ollama", "provider": "Ollama", "port": 11434, "base_url": "http://127.0.0.1:11434/v1",
         "models": ["gemma4:12b-nvfp4", "lfm3:1.7b-nvfp4"], "latency_ms": 12},
    ]
    added = servers.merge_discovered_endpoints(s, found)
    assert added == 2
    # Idempotent on second call
    assert servers.merge_discovered_endpoints(s, found) == 0
    assert any(e.provider_key == "ollama" and e.model == "gemma4:12b-nvfp4" for e in s.endpoints)
    summary = servers.provider_status_summary(s.endpoints, found)
    ol = next(p for p in summary if p["key"] == "ollama")
    assert ol["online"] is True
    assert ol["count"] == 2
