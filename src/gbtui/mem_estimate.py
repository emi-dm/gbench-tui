"""Model inference memory estimation powered by `hf-mem` (Safetensors, GGUF, ONNX).

Uses `hf_mem.run()` directly on Hugging Face repo IDs or local GGUF/checkpoint paths without
downloading full weights, adding local LoRA GGUF size when attached.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import hf_mem
from hf_mem import _render as hf_render

from . import sysmem
from .config import Endpoint

_GIB = 1024 ** 3


def valid_kv_dtypes(fmt: str = "safetensors") -> tuple[str, ...]:
    """Return the exact `--kv-cache-dtype` values accepted by `hf-mem` for `fmt`."""
    f = str(fmt or "").strip().lower()
    if f == "onnx":
        return ("auto",)
    if f == "gguf":
        try:
            from hf_mem import _gguf
            return ("auto", *tuple(_gguf.CACHE_TYPES))
        except Exception:  # noqa: BLE001
            return ("auto", "F16", "BF16", "F32", "Q8_0", "Q4_0", "Q4_1", "IQ4_NL", "Q5_0", "Q5_1")
    try:
        from hf_mem import _config
        return tuple(_config.KV_CACHE_DTYPES)
    except Exception:  # noqa: BLE001
        return ("auto", "bfloat16", "float16", "fp8", "fp8_e4m3", "fp8_e5m2")


def normalize_kv_dtype(kv_cache_dtype: str, *, fmt: str | None = None, target: str = "") -> str:
    """Normalize friendly aliases (e.g. fp16/bf16) into the exact KV dtype expected by `hf-mem`."""
    raw = str(kv_cache_dtype or "auto").strip()
    if not raw or raw.lower() == "auto":
        return "auto"
    is_gguf = (str(fmt or "").lower() == "gguf") or target.lower().endswith(".gguf")
    low = raw.lower()
    if is_gguf:
        gguf_alias = {
            "fp16": "F16",
            "float16": "F16",
            "f16": "F16",
            "bf16": "BF16",
            "bfloat16": "BF16",
            "fp32": "F32",
            "float32": "F32",
            "f32": "F32",
            "int8": "Q8_0",
            "q8": "Q8_0",
            "q8_0": "Q8_0",
            "q4": "Q4_0",
            "q4_0": "Q4_0",
            "q4_1": "Q4_1",
            "iq4_nl": "IQ4_NL",
            "q5_0": "Q5_0",
            "q5_1": "Q5_1",
        }
        return gguf_alias.get(low, raw.upper())
    st_alias = {
        "fp16": "float16",
        "f16": "float16",
        "half": "float16",
        "bf16": "bfloat16",
    }
    return st_alias.get(low, raw)


@dataclass
class MemReport:
    target: str
    fmt: str
    total_bytes: int
    weights_bytes: int
    kv_cache_bytes: int
    overhead_bytes: int
    lora_bytes: int = 0
    recommended_bytes: int | None = None
    fits: bool | None = None
    warnings: list[str] = field(default_factory=list)
    markdown: str = ""
    raw: dict[str, Any] = field(default_factory=dict)
    max_model_len: int | None = None
    batch_size: int = 1
    kv_cache_dtype: str = "auto"
    gpu_memory: str = ""
    lora_path: str = ""

    @property
    def total_gib(self) -> float:
        return round((self.total_bytes + self.lora_bytes) / _GIB, 2)

    @property
    def weights_gib(self) -> float:
        return round(self.weights_bytes / _GIB, 2)

    @property
    def kv_cache_gib(self) -> float:
        return round(self.kv_cache_bytes / _GIB, 2)

    @property
    def overhead_gib(self) -> float:
        return round(self.overhead_bytes / _GIB, 2)

    @property
    def lora_gib(self) -> float:
        return round(self.lora_bytes / _GIB, 2)

    @property
    def recommended_gib(self) -> float | None:
        if self.recommended_bytes is None:
            return None
        return round((self.recommended_bytes + self.lora_bytes) / _GIB, 2)

    @property
    def params_count(self) -> int:
        w = self.raw.get("weights") if isinstance(self.raw, dict) else None
        if isinstance(w, dict):
            return int(w.get("count") or w.get("parameters") or 0)
        return 0

    @property
    def dtypes_breakdown(self) -> list[tuple[str, float]]:
        """List of (dtype_name, gib) sorted largest-first from hf-mem weights metadata."""
        w = self.raw.get("weights") if isinstance(self.raw, dict) else None
        if not isinstance(w, dict):
            return []
        dt_map = w.get("dtypes") or w.get("by_dtype") or {}
        if not isinstance(dt_map, dict):
            return []
        out: list[tuple[str, float]] = []
        for k, v in dt_map.items():
            b = v.get("bytes", 0) if isinstance(v, dict) else (int(v) if isinstance(v, (int, float)) else 0)
            if b > 0:
                out.append((str(k), round(b / _GIB, 2)))
        return sorted(out, key=lambda item: item[1], reverse=True)

    @property
    def capacity_gib(self) -> float | None:
        fit = self.raw.get("fit") if isinstance(self.raw, dict) else None
        if isinstance(fit, dict):
            for key in ("capacity", "total_capacity", "available", "gpu_memory"):
                val = fit.get(key)
                if isinstance(val, (int, float)) and val > 0:
                    return round(val / _GIB, 2)
        tot = sysmem.total_bytes()
        return round(tot / _GIB, 2) if tot > 0 else None

    @property
    def effective_ctx(self) -> int | None:
        if self.max_model_len:
            return self.max_model_len
        kv = self.raw.get("kv_cache") if isinstance(self.raw, dict) else None
        if isinstance(kv, dict):
            for k in ("max_model_len", "context_length", "seq_len"):
                if kv.get(k):
                    return int(kv[k])
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "format": self.fmt,
            "total_gib": self.total_gib,
            "weights_gib": self.weights_gib,
            "kv_cache_gib": self.kv_cache_gib,
            "overhead_gib": self.overhead_gib,
            "lora_gib": self.lora_gib,
            "recommended_gib": self.recommended_gib,
            "fits": self.fits,
            "warnings": list(self.warnings),
            "hf_mem": self.raw,
        }


def _host_gpu_or_ram_str() -> str:
    """Default memory ceiling for hf-mem fit check (host total RAM on unified memory / CPU)."""
    tot = sysmem.total_bytes()
    if tot > 0:
        return f"{tot / _GIB:.1f}GiB"
    return ""


def estimate_model(
    target: str,
    *,
    max_model_len: int | None = None,
    batch_size: int = 1,
    kv_cache_dtype: str = "auto",
    gpu_memory: str | None = None,
    fmt: str | None = None,
    file: str | None = None,
    lora_path: str = "",
) -> MemReport:
    """Run `hf_mem.run` on a Hugging Face model ID or local path and return a structured MemReport."""
    target_s = str(target or "").strip()
    if not target_s:
        raise ValueError("Model ID or local path is required for hf-mem estimation.")

    mem_cap = gpu_memory if gpu_memory is not None else (_host_gpu_or_ram_str() or None)
    kv_norm = normalize_kv_dtype(kv_cache_dtype or "auto", fmt=fmt, target=target_s)
    # Detect Ollama-style tags (e.g. `lfm3:1.7b-nvfp4`) early with a clear, actionable error
    if (
        ":" in target_s
        and "/" not in target_s
        and not target_s.startswith(("http://", "https://"))
        and not Path(target_s).expanduser().exists()
    ):
        raise ValueError(
            f"`{target_s}` looks like a local server/Ollama tag, not a Hugging Face repo ID (`org/name`) or local `.gguf` file. "
            "Pass an HF repo ID (e.g. `LiquidAI/LFM2.5-1.2B-Instruct`), a local `.gguf` path, or set `--tokenizer` on the saved endpoint."
        )
    res = hf_mem.run(
        target_s,
        file=file,
        max_model_len=max_model_len,
        batch_size=max(1, int(batch_size or 1)),
        kv_cache_dtype=kv_norm,
        gpu_memory=mem_cap,
        format=fmt,
    )

    if isinstance(res, hf_mem.Listing):
        md = hf_render.markdown(res)
        raise ValueError(
            f"`{target_s}` contains multiple files/quantizations; pass `--file` or specify a single GGUF.\n\n{md}"
        )

    lora_bytes = 0
    if lora_path:
        lp = Path(lora_path).expanduser()
        if lp.is_file():
            try:
                lora_bytes = int(lp.stat().st_size * 1.15)
            except OSError:
                lora_bytes = 0

    fits: bool | None = None
    if res.fit is not None:
        fits = bool(getattr(res.fit, "fits", None)) if hasattr(res.fit, "fits") else None
        if fits is None and isinstance(res.fit.to_dict(), dict):
            fits = res.fit.to_dict().get("fits")

    md = hf_render.markdown(res)
    if lora_bytes:
        md += f"\n\n- **Attached LoRA (`{Path(lora_path).name}`)**: +{lora_bytes / _GIB:.2f} GiB\n"

    return MemReport(
        target=target_s,
        fmt=str(res.format),
        total_bytes=int(res.total),
        weights_bytes=int(res.weights.bytes),
        kv_cache_bytes=int(res.kv_cache.bytes) if res.kv_cache else 0,
        overhead_bytes=int(res.overhead.bytes) if res.overhead else 0,
        lora_bytes=lora_bytes,
        recommended_bytes=int(res.recommended_gpu_memory) if res.recommended_gpu_memory is not None else None,
        fits=fits,
        warnings=list(res.warnings or []),
        markdown=md,
        raw=res.to_dict(),
        max_model_len=max_model_len,
        batch_size=max(1, int(batch_size or 1)),
        kv_cache_dtype=kv_norm,
        gpu_memory=str(mem_cap or ""),
        lora_path=str(lora_path or ""),
    )


def estimate_endpoint(
    ep: Endpoint,
    *,
    kv_cache_dtype: str = "auto",
    gpu_memory: str | None = None,
) -> MemReport:
    """Estimate memory for an Endpoint: uses local GGUF if set, else HF tokenizer/model repo ID."""
    if ep.gguf and Path(ep.gguf).expanduser().is_file():
        per_slot_ctx = max(512, int(ep.ctx) // max(1, int(ep.parallel or 1)))
        return estimate_model(
            str(Path(ep.gguf).expanduser()),
            max_model_len=per_slot_ctx,
            batch_size=max(1, int(ep.parallel or 1)),
            kv_cache_dtype=kv_cache_dtype,
            gpu_memory=gpu_memory,
            fmt="gguf",
            lora_path=ep.lora,
        )
    # Remote / Ollama / Docker Model Runner / vLLM endpoint: use HF repo id from tokenizer or model
    target = ""
    for cand in (ep.tokenizer, ep.model):
        s = str(cand or "").strip()
        if "/" in s and not s.startswith("ai/"):
            target = s
            break
    if not target:
        target = ep.tokenizer or ep.model
    if not target:
        raise ValueError(
            f"Endpoint '{ep.name}' has no local GGUF or Hugging Face model/tokenizer ID to pass to hf-mem."
        )
    return estimate_model(
        target,
        max_model_len=ep.ctx if ep.ctx else None,
        batch_size=max(1, int(ep.parallel or 1)),
        kv_cache_dtype=kv_cache_dtype,
        gpu_memory=gpu_memory,
        lora_path=ep.lora,
    )
