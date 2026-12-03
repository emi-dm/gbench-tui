"""Harness Lens integration (`https://huggingface.co/spaces/harness-hub/harness-lens`).

Reads verified coding-agent harness specifications (`harnesses/<id>/harness.yaml` — system prompt,
tools, edit format, agent loop, compaction, subagents, permissions, instructions/memory,
extensibility, providers) from Hugging Face Spaces with a bundled offline seed of 8 core harnesses
and local disk caching under `~/.cache/gbench-tui/harness-lens/`.

Never alters `gbench` scores: provides side-by-side harness comparison, LoRA <-> harness mapping,
and pre-run compatibility checks (`gbench` suites × endpoint × target harness).
"""
from __future__ import annotations

import json
import shutil
import urllib.error
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from . import catalog, config

SPACE_URL = "https://huggingface.co/spaces/harness-hub/harness-lens"
_API_TREE_URL = "https://huggingface.co/api/spaces/harness-hub/harness-lens/tree/main/harnesses"
_RAW_BASE_URL = "https://huggingface.co/spaces/harness-hub/harness-lens/raw/main/harnesses"

DIMENSIONS: tuple[tuple[str, str], ...] = (
    ("system_prompt", "System Prompt"),
    ("tools", "Tools"),
    ("edit_format", "Edit Format"),
    ("agent_loop", "Agent Loop"),
    ("compaction", "Compaction"),
    ("subagents", "Subagents"),
    ("permissions", "Permissions"),
    ("instructions_memory", "Instructions & Memory"),
    ("extensibility", "Extensibility"),
    ("providers", "Providers"),
)

_HARNESS_ALIASES: dict[str, str] = {
    "hermes": "hermes-agent",
    "hermes-agent": "hermes-agent",
    "pi": "pi",
    "pi-agent": "pi",
    "opencode": "opencode",
    "open-code": "opencode",
    "claude-code": "claude-code",
    "claudecode": "claude-code",
    "codex": "codex",
    "openhands": "openhands",
    "open-hands": "openhands",
    "aider": "aider",
    "gemini": "gemini-cli",
    "gemini-cli": "gemini-cli",
}


def _cache_dir() -> Path:
    d = config.cache_dir() / "harness-lens"
    d.mkdir(parents=True, exist_ok=True)
    return d


@lru_cache(maxsize=1)
def _seed_data() -> dict[str, dict[str, Any]]:
    p = Path(__file__).resolve().parent / "assets" / "harness_lens_seed.json"
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return dict(raw.get("harnesses") or {})
    except (OSError, ValueError):
        return {}


def resolve_harness_id(source: str | config.Endpoint | None) -> str:
    """Resolve an Endpoint, LoRA filename, or shorthand name to its official Harness Lens ID."""
    if source is None:
        return ""
    if isinstance(source, config.Endpoint):
        h = source.effective_harness or config.detect_harness(source.lora) or config.detect_harness(source.name)
        raw = h or source.effective_adapter
    else:
        raw = str(source or "").strip()
    if not raw:
        return ""
    low = raw.lower().strip().replace("_", "-")
    for suffix in ("-lora", "-adapted"):
        if low.endswith(suffix):
            low = low[: -len(suffix)]
    if low in _HARNESS_ALIASES:
        return _HARNESS_ALIASES[low]
    if low in _seed_data():
        return low
    detected = config.detect_harness(low)
    return _HARNESS_ALIASES.get(detected, detected)


def fetch_remote_index(timeout: float = 8.0) -> list[str]:
    """Fetch the live list of all harness IDs published in `harness-hub/harness-lens`."""
    req = urllib.request.Request(_API_TREE_URL, headers={"User-Agent": "gbench-tui"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        items = json.loads(r.read().decode("utf-8", errors="replace"))
    ids = sorted(
        it["path"].split("/", 1)[1]
        for it in items
        if isinstance(it, dict) and it.get("type") == "directory" and "/" in str(it.get("path", ""))
    )
    (_cache_dir() / "index.json").write_text(json.dumps(ids, indent=2), encoding="utf-8")
    return ids


def _cached_index() -> list[str]:
    idx_f = _cache_dir() / "index.json"
    if idx_f.is_file():
        try:
            data = json.loads(idx_f.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [str(x) for x in data]
        except (OSError, ValueError):
            pass
    return []


def _normalize_yaml(hid: str, d: dict[str, Any]) -> dict[str, Any]:
    dims: dict[str, dict[str, Any]] = {}
    for dk, dv in (d.get("dimensions") or {}).items():
        if isinstance(dv, dict):
            dims[dk] = {
                "headline": str(dv.get("headline") or ""),
                "summary": str(dv.get("summary") or "").strip(),
                "fields": dv.get("fields") or {},
                "refs": (dv.get("refs") or [])[:4],
            }
    return {
        "id": str(d.get("id") or hid),
        "name": str(d.get("name") or hid),
        "vendor": str(d.get("vendor") or ""),
        "tagline": str(d.get("tagline") or ""),
        "repo": str(d.get("repo") or ""),
        "homepage": str(d.get("homepage") or ""),
        "language": str(d.get("language") or ""),
        "license": str(d.get("license") or ""),
        "ref": str(d.get("ref") or ""),
        "snapshot_date": str(d.get("snapshot_date") or ""),
        "surfaces": list(d.get("surfaces") or []),
        "dimensions": dims,
    }


def fetch_harness(hid: str, timeout: float = 10.0) -> dict[str, Any]:
    """Download `harnesses/<hid>/harness.yaml` from Hugging Face Spaces and cache locally."""
    hid_s = resolve_harness_id(hid) or str(hid or "").strip().lower()
    url = f"{_RAW_BASE_URL}/{hid_s}/harness.yaml"
    req = urllib.request.Request(url, headers={"User-Agent": "gbench-tui"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = yaml.safe_load(r.read().decode("utf-8", errors="replace"))
    if not isinstance(raw, dict):
        raise ValueError(f"Unexpected YAML payload for harness '{hid_s}'")
    norm = _normalize_yaml(hid_s, raw)
    (_cache_dir() / f"{hid_s}.json").write_text(json.dumps(norm, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return norm


def load_harness(hid: str, *, allow_remote: bool = True, refresh: bool = False) -> dict[str, Any] | None:
    """Load a harness profile from local cache, bundled offline seed, or live HF Space."""
    hid_s = resolve_harness_id(hid) or str(hid or "").strip().lower()
    if not hid_s:
        return None
    cache_f = _cache_dir() / f"{hid_s}.json"
    if not refresh and cache_f.is_file():
        try:
            return json.loads(cache_f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if not refresh and hid_s in _seed_data():
        return _seed_data()[hid_s]
    if allow_remote:
        try:
            return fetch_harness(hid_s)
        except (urllib.error.URLError, OSError, ValueError):
            return _seed_data().get(hid_s)
    return _seed_data().get(hid_s)


def list_harnesses(*, sync_remote: bool = False) -> list[dict[str, Any]]:
    """Return all known harnesses (bundled seed + cached + optionally live 47-harness index from HF Space)."""
    seed = _seed_data()
    all_ids: set[str] = set(seed.keys())
    all_ids.update(_cached_index())
    for fp in _cache_dir().glob("*.json"):
        if fp.name != "index.json":
            all_ids.add(fp.stem)
    if sync_remote:
        try:
            all_ids.update(fetch_remote_index())
        except (urllib.error.URLError, OSError, ValueError):
            pass

    out: list[dict[str, Any]] = []
    for hid in sorted(all_ids):
        cached = load_harness(hid, allow_remote=False)
        if cached:
            out.append({
                "id": hid,
                "name": cached.get("name") or hid,
                "vendor": cached.get("vendor") or "",
                "language": cached.get("language") or "",
                "tagline": cached.get("tagline") or "",
                "cached": True,
                "tools_headline": ((cached.get("dimensions") or {}).get("tools") or {}).get("headline", ""),
            })
        else:
            out.append({
                "id": hid,
                "name": hid,
                "vendor": "",
                "language": "",
                "tagline": "Fetch full verified spec from harness-hub/harness-lens on open",
                "cached": False,
                "tools_headline": "",
            })
    return out


def compare_harnesses(id_a: str, id_b: str, *, allow_remote: bool = True) -> dict[str, Any]:
    """Compare two harnesses side by side across all 10 Harness Lens dimensions."""
    a = load_harness(id_a, allow_remote=allow_remote)
    b = load_harness(id_b, allow_remote=allow_remote)
    if not a or not b:
        missing = id_a if not a else id_b
        raise ValueError(f"Could not load harness '{missing}' from cache or Harness Lens Space.")
    rows = []
    for key, label in DIMENSIONS:
        da = (a.get("dimensions") or {}).get(key) or {}
        db = (b.get("dimensions") or {}).get(key) or {}
        rows.append({
            "key": key,
            "label": label,
            "a_headline": da.get("headline", "—"),
            "b_headline": db.get("headline", "—"),
            "a_fields": da.get("fields") or {},
            "b_fields": db.get("fields") or {},
        })
    return {
        "source": SPACE_URL,
        "a": {k: a.get(k) for k in ("id", "name", "vendor", "language", "license", "ref", "repo", "tagline")},
        "b": {k: b.get(k) for k in ("id", "name", "vendor", "language", "license", "ref", "repo", "tagline")},
        "dimensions": rows,
    }


def compatibility_check(
    ep: config.Endpoint,
    suites: list[str] | None = None,
    harness_id: str | None = None,
) -> dict[str, Any]:
    """Pre-run compatibility checklist combining Endpoint, Harness Lens profile & selected `gbench` suites."""
    hid = resolve_harness_id(harness_id or ep)
    hprof = load_harness(hid, allow_remote=False) if hid else None
    checks: list[dict[str, str]] = []

    # 1. Harness profile & context sizing
    if hprof:
        dims = hprof.get("dimensions") or {}
        tools_h = (dims.get("tools") or {}).get("headline", "")
        edit_h = (dims.get("edit_format") or {}).get("headline", "")
        comp_h = (dims.get("compaction") or {}).get("headline", "")
        sp_h = (dims.get("system_prompt") or {}).get("headline", "")
        checks.append({
            "level": "info",
            "title": f"Target Harness: {hprof['name']} ({hprof.get('language') or '?'} · {hprof.get('ref') or 'latest'})",
            "detail": f"Tools: {tools_h[:110]} | Edit: {edit_h[:90]}",
        })
        if ep.gguf and ep.ctx < config.HARNESS_MIN_CTX:
            checks.append({
                "level": "warn",
                "title": f"Context length ({ep.ctx}) is low for {hprof['name']}",
                "detail": f"{hprof['name']} appends system prompt + tool definitions ({sp_h[:70]}). Recommend ctx >= 32768–65536.",
            })
        else:
            checks.append({
                "level": "ok",
                "title": f"Context budget ready ({ep.ctx or 'server-managed'})",
                "detail": f"Compaction strategy in {hprof['name']}: {comp_h[:110] or 'standard'}",
            })
        if ep.gguf:
            checks.append({
                "level": "ok",
                "title": "llama-server --jinja enabled automatically",
                "detail": f"Required for structured tool calls & chat templates used by {hprof['name']}.",
            })
    else:
        checks.append({
            "level": "info",
            "title": "No target agent harness attached to this endpoint",
            "detail": "Base model / generic endpoint. Attach a LoRA (1 → l) or open Harness Lens (L) to inspect coding-agent harnesses.",
        })

    # 2. Endpoint runtime & MLX/Ollama notes
    if ep.is_mlx:
        checks.append({
            "level": "ok",
            "title": "Apple MLX backend detected",
            "detail": "Run will be tagged `backend:mlx` in gbench for clean MLX vs GGUF comparisons.",
        })
    if not ep.tokenizer:
        checks.append({
            "level": "warn",
            "title": "No HF --tokenizer set on endpoint",
            "detail": "Optional for basic evals, but recommended for Golden chat-template leak checks and --personal perf sizing.",
        })

    # 3. Selected gbench suites requirements
    cat_suites = {s["name"]: s for s in catalog.load().get("suites") or []}
    sel = [s for s in (suites or []) if s in cat_suites]
    sandbox_suites = [s for s in sel if cat_suites[s].get("sandboxed")]
    tool_suites = [s for s in sel if cat_suites[s].get("tool_calling")]
    long_suites = [s for s in sel if "LONG CONTEXT" in str(cat_suites[s].get("pillar", "")).upper()]

    if sandbox_suites:
        has_docker = shutil.which("docker") is not None
        checks.append({
            "level": "ok" if has_docker else "warn",
            "title": f"Sandboxed Coding/Agent suites: {', '.join(sandbox_suites[:5])}",
            "detail": (
                "Docker CLI detected. Inference runs on your endpoint while gbench executes tests in Docker. Run --preflight first."
                if has_docker
                else "Docker CLI not found in PATH! Sandboxed suites need Docker running; use `cruxeval` for HTTP-only Coding."
            ),
        })
    if tool_suites:
        no_tools_harness = hprof and hprof.get("id") == "aider"
        checks.append({
            "level": "warn" if no_tools_harness else "ok",
            "title": f"Tool-calling suites selected: {', '.join(tool_suites[:5])}",
            "detail": (
                "Aider does not use model-callable function tools; results on tool-calling suites may not reflect Aider workflows."
                if no_tools_harness
                else "Ensure your endpoint supports OpenAI `tools` / function calling (Ollama / llama-server --jinja / vLLM)."
            ),
        })
    if long_suites and ep.gguf and ep.ctx < 32768:
        checks.append({
            "level": "warn",
            "title": f"Long-context suites ({', '.join(long_suites[:4])}) with ctx={ep.ctx}",
            "detail": "Increase llama-server ctx to 32768–131072 and check VRAM fit first with `1 → m` (hf-mem).",
        })

    n_warn = sum(1 for c in checks if c["level"] == "warn")
    return {
        "endpoint": ep.name,
        "harness_id": hid,
        "harness_name": hprof["name"] if hprof else "",
        "warnings": n_warn,
        "checks": checks,
        "space_url": SPACE_URL,
    }
