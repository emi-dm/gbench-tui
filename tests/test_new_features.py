"""Tests for hf-mem integration, LoRA Scale Arena, dry-run/preflight probes, shard merge, and Radar/Scatter HTML."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from conftest import make_sample_run

from gbtui import cli, config, leaderboard, mem_estimate, results as R, runner


@dataclass
class _FakeWeights:
    bytes: int

    def to_dict(self) -> dict:
        return {"bytes": self.bytes}


@dataclass
class _FakeKV:
    bytes: int

    def to_dict(self) -> dict:
        return {"bytes": self.bytes}


@dataclass
class _FakeOverhead:
    bytes: int

    def to_dict(self) -> dict:
        return {"bytes": self.bytes}


@dataclass
class _FakeFit:
    fits: bool = True

    def to_dict(self) -> dict:
        return {"fits": self.fits}


@dataclass
class _FakeEstimate:
    model: str
    format: str = "safetensors"
    weights: _FakeWeights = None  # type: ignore[assignment]
    kv_cache: _FakeKV = None  # type: ignore[assignment]
    overhead: _FakeOverhead = None  # type: ignore[assignment]
    fit: _FakeFit = None  # type: ignore[assignment]
    warnings: list = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        self.weights = self.weights or _FakeWeights(4 * 1024**3)
        self.kv_cache = self.kv_cache or _FakeKV(1 * 1024**3)
        self.overhead = self.overhead or _FakeOverhead(int(0.5 * 1024**3))
        self.fit = self.fit or _FakeFit(True)
        self.warnings = self.warnings or []

    @property
    def total(self) -> int:
        return self.weights.bytes + self.kv_cache.bytes + self.overhead.bytes

    @property
    def recommended_gpu_memory(self) -> int:
        return int(self.total * 1.1)

    def to_dict(self) -> dict:
        return {"model": self.model, "total": self.total}


def test_hf_mem_estimate_and_cli(tmp_path: Path, monkeypatch, capsys) -> None:
    lora_file = tmp_path / "test-lora.gguf"
    lora_file.write_bytes(b"0" * (100 * 1024 * 1024))  # 100 MiB

    monkeypatch.setattr(mem_estimate.hf_mem, "run", lambda target, **kw: _FakeEstimate(model=target))
    monkeypatch.setattr(mem_estimate.hf_render, "markdown", lambda est: f"# {est.model}\n\nTotal: 5.50 GiB")

    rep = mem_estimate.estimate_model("google/gemma-3-4b-it", max_model_len=8192, lora_path=str(lora_file))
    assert rep.weights_gib == 4.0
    assert rep.kv_cache_gib == 1.0
    assert rep.lora_gib > 0.1
    assert rep.total_gib > 5.5
    assert rep.fits is True

    monkeypatch.setenv("GBTUI_HOME", str(tmp_path / "cfg"))
    assert cli.main(["mem", "google/gemma-3-4b-it", "--ctx", "8192", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["weights_gib"] == 4.0
    assert payload["target"] == "google/gemma-3-4b-it"


def test_lora_scale_arena_specs() -> None:
    ep = config.Endpoint(name="gemma-q4", gguf="/models/gemma-Q4_K_M.gguf", model="gemma-q4")
    s = config.Settings(endpoints=[ep])
    specs = runner.build_lora_scale_arena_specs(ep, "/loras/math-lora.gguf", [0.0, 0.5, 1.0], "smoke", s)
    # smoke has 2 steps (golden + evals), 3 scales -> 6 specs
    assert len(specs) == 6
    assert specs[0].endpoint.lora == ""
    assert specs[0].endpoint.name.endswith("-base")
    assert specs[2].endpoint.lora == "/loras/math-lora.gguf"
    assert specs[2].endpoint.lora_scale == 0.5
    argv = runner.gbench_args(specs[2], "/tmp/r")
    assert "lora_scale:0.5" in argv
    assert any(tok.startswith("lora:") for tok in argv)


def test_leaderboard_html_contains_radar_and_scatter(tmp_path: Path) -> None:
    res_dir = tmp_path / "results"
    r1 = make_sample_run(res_dir, "run-base", model="gemma-3-4b-Q4_K_M", score=72.0)
    (r1 / "gbtui.json").write_text(
        json.dumps({"status": "ok", "spec": {"endpoint": {"name": "gemma-base", "est_mem_gb": 4.2, "quant": "Q4_K_M"}}}),
        encoding="utf-8",
    )
    r2 = make_sample_run(res_dir, "run-lora", model="gemma-3-4b-Q4_K_M", score=86.0)
    (r2 / "gbtui.json").write_text(
        json.dumps({"status": "ok", "spec": {"endpoint": {"name": "gemma-lora", "est_mem_gb": 4.4, "quant": "Q4_K_M", "adapter_name": "math-r16"}}}),
        encoding="utf-8",
    )
    runs = R.load_runs(res_dir)
    lb = leaderboard.build(runs)
    js = leaderboard.to_json_dict(lb)
    assert any(m["est_mem_gb"] == 4.2 for m in js["models"])
    assert any(m["is_lora"] for m in js["models"])

    html_doc = leaderboard.to_html(lb, theme_name="aurora")
    assert "renderRadar" in html_doc
    assert "renderScatter" in html_doc
    assert "Pareto" in html_doc
    assert "est_mem_gb" in html_doc


def test_merge_shards_delegates_to_gbench(tmp_path: Path, monkeypatch) -> None:
    called: dict = {}

    def fake_merge(dirs, out_dir, dry_run=False):
        called["dirs"] = dirs
        called["out_dir"] = out_dir
        called["dry_run"] = dry_run
        return {"merged": len(dirs)}

    monkeypatch.setattr(runner, "gbench_merge_runs", fake_merge)
    d1, d2, out = tmp_path / "s1", tmp_path / "s2", tmp_path / "merged"
    d1.mkdir()
    d2.mkdir()
    res = runner.merge_shards([d1, d2], out, dry_run=True)
    assert res["ok"] is True
    assert called["dry_run"] is True
    assert len(called["dirs"]) == 2


def test_kv_cache_dtypes_mlx_and_apple_gpu() -> None:
    from gbtui import servers, sysmem

    # Format-specific KV cache dtypes + friendly alias normalization
    st_dtypes = mem_estimate.valid_kv_dtypes("safetensors")
    assert "float16" in st_dtypes and "bfloat16" in st_dtypes and "fp16" not in st_dtypes
    gguf_dtypes = mem_estimate.valid_kv_dtypes("gguf")
    assert "F16" in gguf_dtypes and "Q8_0" in gguf_dtypes
    assert mem_estimate.valid_kv_dtypes("onnx") == ("auto",)
    assert mem_estimate.normalize_kv_dtype("fp16", fmt="safetensors") == "float16"
    assert mem_estimate.normalize_kv_dtype("bf16", fmt="safetensors") == "bfloat16"
    assert mem_estimate.normalize_kv_dtype("fp16", fmt="gguf") == "F16"

    # MLX vs GGUF detection & Ollama metadata enrichment
    s = config.Settings(endpoints=[])
    found = [{
        "kind": "ollama",
        "provider": "Ollama",
        "port": 11434,
        "base_url": "http://127.0.0.1:11434/v1",
        "models": ["gemma4:12b-nvfp4", "glm-ocr:latest"],
        "model_meta": {
            "gemma4:12b-nvfp4": {"runner": "mlx", "format": "safetensors", "quant": "nvfp4", "size": 7714091504, "capabilities": ["vision", "tools"]},
            "glm-ocr:latest": {"runner": "llamacpp", "format": "gguf", "quant": "F16", "size": 2655025740, "capabilities": ["vision"]},
        },
        "latency_ms": 10,
    }]
    assert servers.merge_discovered_endpoints(s, found) == 2
    ep_mlx = next(e for e in s.endpoints if e.model == "gemma4:12b-nvfp4")
    ep_gguf = next(e for e in s.endpoints if e.model == "glm-ocr:latest")
    assert ep_mlx.is_mlx is True and ep_mlx.format_badge == "MLX"
    assert ep_gguf.is_mlx is False and ep_gguf.format_badge == "GGUF"
    assert "backend:mlx" in runner._lora_tags(ep_mlx)
    assert "backend:mlx" not in runner._lora_tags(ep_gguf)

    # Apple GPU info runs cleanly without raising
    info = sysmem.host_gpu_info()
    if info is not None:
        assert info["name"] and info["summary"]
