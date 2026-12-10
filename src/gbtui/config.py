"""Settings and endpoints for gbench-tui, kept in ~/.config/gbench-tui/config.json.

An *endpoint* is what gbench calls `--remote-endpoint`: any OpenAI-compatible `/v1` server
(Ollama, Docker Model Runner, llama-server, LM Studio, vLLM, or remote). It may also name a local
GGUF file, in which case gbench-tui starts `llama-server` on demand. Fine-tuned models are merged
and served under their own model id, like any other endpoint.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import re
import tempfile
import threading
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None  # type: ignore[assignment]

_QUANT_RE = re.compile(
    r"(?:^|(?<=[\s._:/@(-]))("
    r"UD[-_](?:IQ[1-4][_-](?:XXS|XS|NL|[SML])|Q[2-8][_-](?:K(?:[_-](?:XXS|XS|XL|[SML]))?|[01]|NL))"
    r"|IQ[1-4][_-](?:XXS|XS|NL|[SML])"
    r"|TQ[12][_-][0-9]"
    r"|Q[2-8][_-]K(?:[_-](?:XXS|XS|XL|[SML]))?"
    r"|Q[458][_-][01]"
    r"|Q[2-8]_NL"
    r"|MXFP[48]|NVFP4"
    r"|BF16|FP32|F32|FP16|F16|FP8(?:[_-]E[45]M[23])?|FP4"
    r"|INT[48]|W[248]A(?:4|8|16)"
    r"|AWQ|GPTQ|EXL2"
    r"|[23468]BIT"
    r")(?=$|[\s._:/@)-])",
    re.IGNORECASE,
)

_QUANT_BITS: dict[str, float] = {
    "IQ1_S": 1.56, "TQ1_0": 1.70, "IQ1_M": 1.75,
    "2BIT": 2.00, "IQ2_XXS": 2.06, "TQ2_0": 2.10, "IQ2_XS": 2.31,
    "IQ2_S": 2.50, "Q2_K_S": 2.50, "Q2_K": 2.63, "IQ2_M": 2.70, "Q2_K_L": 2.90,
    "3BIT": 3.00, "IQ3_XXS": 3.06, "IQ3_XS": 3.30, "IQ3_S": 3.50, "Q3_K_S": 3.50,
    "IQ3_M": 3.70, "Q3_K": 3.80, "Q3_K_M": 3.91, "Q3_K_L": 4.27, "Q3_K_XL": 4.40,
    "4BIT": 4.00, "INT4": 4.00, "FP4": 4.00, "W4A16": 4.00, "AWQ": 4.00, "GPTQ": 4.00,
    "IQ4_XS": 4.25, "MXFP4": 4.25, "NVFP4": 4.25, "IQ4_NL": 4.50, "Q4_0": 4.50,
    "Q4_K_S": 4.58, "Q4_K": 4.80, "Q4_K_M": 4.85, "Q4_1": 5.00, "Q4_K_L": 5.00, "Q4_K_XL": 5.10,
    "Q5_0": 5.50, "Q5_K_S": 5.54, "Q5_K": 5.65, "Q5_K_M": 5.69, "Q5_K_L": 5.80, "Q5_1": 6.00,
    "6BIT": 6.00, "Q6_K": 6.56, "Q6_K_L": 6.70, "Q6_K_XL": 6.80,
    "8BIT": 8.00, "INT8": 8.00, "FP8": 8.00, "FP8_E4M3": 8.00, "FP8_E5M2": 8.00,
    "W8A8": 8.00, "W8A16": 8.00, "MXFP8": 8.25, "Q8_0": 8.50, "Q8_K": 8.50, "Q8_K_XL": 8.70,
    "F16": 16.0, "FP16": 16.0, "BF16": 16.0, "F32": 32.0, "FP32": 32.0,
}

# Known agent harnesses (ordered longest-first so compound names match before substrings)
KNOWN_HARNESSES = ("claude-code", "openhands", "opencode", "hermes", "codex", "aider", "pi")
_HARNESS_RE = re.compile(
    r"(?:^|(?<=[\s._:/@(-]))("
    r"claude[-_]?code|open[-_]?hands|open[-_]?code|hermes|codex|aider|pi"
    r")(?=$|[\s._:/@)-]|[-_](?:gguf|agent))",
    re.IGNORECASE,
)
HARNESS_MIN_CTX = 32768


def normalize_harness(h: str) -> str:
    """Canonical lowercase harness name: 'OpenCode' -> 'opencode', 'claude_code' -> 'claude-code'."""
    s = str(h or "").strip().lower().replace("_", "-")
    if not s:
        return ""
    aliases = {
        "claudecode": "claude-code",
        "claude-code": "claude-code",
        "open-code": "opencode",
        "opencode": "opencode",
        "open-hands": "openhands",
        "openhands": "openhands",
        "hermes-agent": "hermes",
        "hermes": "hermes",
        "pi-agent": "pi",
        "pi": "pi",
        "codex": "codex",
        "aider": "aider",
    }
    return aliases.get(s, s)


def detect_harness(text: str) -> str:
    """Detect a harness identifier (pi, opencode, hermes, …) from a filename, repo or endpoint name."""
    s = str(text or "").strip()
    if not s:
        return ""
    if s.lower().endswith(".gguf"):
        s = Path(s).stem
    elif "/" in s:
        s = s.rsplit("/", 1)[-1]
    m = _HARNESS_RE.search(s)
    return normalize_harness(m.group(1)) if m else ""


def normalize_quant(q: str) -> str:
    """Canonical uppercase quantization tag, e.g. 'q4-k-m' -> 'Q4_K_M', 'ud_q4_k_xl' -> 'UD-Q4_K_XL'."""
    s = str(q or "").strip().upper()
    if not s:
        return ""
    if s.startswith(("UD-", "UD_")):
        return "UD-" + s[3:].replace("-", "_")
    return s.replace("-", "_")


def detect_quant(text: str) -> str:
    """Detect a quantization tag from a GGUF path, model id, or endpoint name; '' if none."""
    s = str(text or "").strip()
    if not s:
        return ""
    if s.lower().endswith(".gguf"):
        s = Path(s).stem
    elif "/" in s and "." in s.rsplit("/", 1)[-1]:
        s = s.rsplit("/", 1)[-1]
    m = _QUANT_RE.search(s)
    return normalize_quant(m.group(1)) if m else ""


def split_model_quant(text: str, explicit_quant: str = "") -> tuple[str, str]:
    """Return (base_model, canonical_quant) with any embedded quant token stripped from base_model."""
    raw = str(text or "").strip()
    if raw.lower().endswith(".gguf"):
        raw = Path(raw).stem
    raw = re.sub(r"[-_]\d{5}-of-\d{5}$", "", raw)
    q = normalize_quant(explicit_quant) or detect_quant(raw)
    if not raw:
        return ("", q)
    base = raw
    if q:
        # Remove parenthesized quant like 'lfm3-1.7b (Q8_0)' first
        pat = re.escape(q).replace("_", "[-_]").replace(r"\-", "[-_]")
        base = re.sub(rf"\s*\(\s*{pat}\s*\)\s*", " ", base, flags=re.IGNORECASE)
        base = re.sub(rf"(?:^|[\s._:/@-]){pat}(?=$|[\s._:/@-])", "", base, count=1, flags=re.IGNORECASE)
        base = re.sub(r"[\s._:@-]+$", "", base).strip()
        base = re.sub(r"^[\s._:@-]+", "", base).strip()
    return (base or raw, q)


def quant_bits(quant: str) -> float | None:
    """Approximate effective bits-per-weight for ordering & quantization charts."""
    q = normalize_quant(quant)
    if not q:
        return None
    if q in _QUANT_BITS:
        return _QUANT_BITS[q]
    if q.startswith("UD-"):
        inner = _QUANT_BITS.get(q[3:])
        if inner is not None:
            return round(inner + 0.05, 2)
    m = re.match(r"(?:UD-)?(?:I|T)?Q([1-8])", q)
    if m:
        return float(m.group(1)) + 0.5
    m = re.search(r"([23468])BIT", q)
    if m:
        return float(m.group(1))
    return None


def config_dir() -> Path:
    d = Path(os.environ.get("GBTUI_HOME") or Path.home() / ".config" / "gbench-tui")
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    """Data shared with the run containers (HF cache, in-flight results)."""
    d = Path(os.environ.get("GBTUI_CACHE") or Path.home() / ".cache" / "gbench-tui")
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Endpoint:
    name: str
    base_url: str = "http://127.0.0.1:8080/v1"
    model: str = ""                 # --models: the id the endpoint serves (or its HF id)
    served_model_id: str = ""       # optional --served-model-id override
    tokenizer: str = ""             # --tokenizer: HF id used by gbench to size prompts / render chat templates
    tokenizer_trust_remote_code: bool = False  # --tokenizer-trust-remote-code for HF repos with custom tokenizer code
    quant: str = ""                 # quantization tag (e.g. Q4_K_M, Q8_0, BF16, FP8); auto-detected if empty
    api_key_env: str = ""           # name of the environment variable holding the key (never the key itself)
    gguf: str = ""                  # optional local .gguf: gbench-tui starts llama-server for it
    target_harness: str = ""        # target coding agent (pi, opencode, claude-code, gemini-cli, …) for config snippets
    ctx: int = 16384                # llama-server context (total, shared by the slots)
    parallel: int = 2               # llama-server slots (concurrent requests)
    extra_args: str = ""            # extra llama-server arguments
    est_mem_gb: float | None = None # cached hf-mem estimated total memory (GiB)
    provider: str = ""              # llama.cpp | ollama | docker-model-runner | lm-studio | vllm | remote (auto if empty)
    runtime_backend: str = ""       # mlx | llamacpp | gguf | safetensors (auto-inferred from Ollama/name if empty)
    notes: str = ""

    @property
    def is_mlx(self) -> bool:
        rb = str(self.runtime_backend or "").strip().lower()
        if rb == "mlx":
            return True
        if rb in ("gguf", "llamacpp", "llama.cpp"):
            return False
        hay = f"{self.model} {self.served_model_id} {self.name} {self.tokenizer} {self.notes}".lower()
        return bool(re.search(r"(?:^|[\s._:/@-])mlx(?=$|[\s._:/@-])", hay))

    @property
    def format_badge(self) -> str:
        """Short visual backend/format tag distinguishing Apple MLX vs GGUF vs Safetensors."""
        if self.is_mlx:
            return "MLX"
        rb = str(self.runtime_backend or "").strip().lower()
        if self.gguf or rb in ("gguf", "llamacpp", "llama.cpp"):
            return "GGUF"
        if rb == "safetensors":
            return "ST"
        return ""

    @property
    def provider_key(self) -> str:
        raw = str(self.provider or "").strip().lower()
        if raw in ("llama.cpp", "llama-server", "llama_cpp", "gguf"):
            return "llama.cpp"
        if raw in ("ollama",):
            return "ollama"
        if raw in ("docker-model-runner", "docker", "dmr"):
            return "docker-model-runner"
        if raw in ("lm-studio", "lmstudio", "lms"):
            return "lm-studio"
        if raw in ("vllm",):
            return "vllm"
        if raw in ("remote", "openai", "api"):
            return "remote"
        # Auto-infer from GGUF, URL, port, notes, or name
        if self.gguf:
            return "llama.cpp"
        url = (self.base_url or "").lower()
        notes = (self.notes or "").lower()
        name = (self.name or "").lower()
        if ":11434" in url or "ollama" in notes or name.startswith("ollama-"):
            return "ollama"
        if ":12434" in url or "/engines/" in url or "docker model runner" in notes or name.startswith("docker-model-runner"):
            return "docker-model-runner"
        if ":1234" in url or "lm studio" in notes or name.startswith("lm-studio"):
            return "lm-studio"
        if ":8000" in url or "vllm" in notes or name.startswith("vllm-"):
            return "vllm"
        if ":8080" in url or ":8081" in url or "llama-server" in notes or "llama.cpp" in notes or name.startswith("llama-"):
            return "llama.cpp"
        return "remote"

    @property
    def provider_label(self) -> str:
        return {
            "llama.cpp": "llama.cpp",
            "ollama": "Ollama",
            "docker-model-runner": "Docker Model Runner",
            "lm-studio": "LM Studio",
            "vllm": "vLLM",
            "remote": "OpenAI / Remote",
        }.get(self.provider_key, "OpenAI / Remote")

    @property
    def effective_quant(self) -> str:
        return (normalize_quant(self.quant)
                or detect_quant(self.gguf)
                or detect_quant(self.model)
                or detect_quant(self.name))

    @property
    def effective_harness(self) -> str:
        return normalize_harness(self.target_harness)

    @property
    def base_model(self) -> str:
        raw = self.model or self.name or (Path(self.gguf).stem if self.gguf else "")
        return split_model_quant(raw, self.effective_quant)[0]

    @property
    def ctx_warning(self) -> str:
        if self.gguf and self.effective_harness and self.ctx < HARNESS_MIN_CTX:
            return (f"ctx {self.ctx} is low for agent harnesses "
                    f"(recommend {HARNESS_MIN_CTX}–65536 for Pi / OpenCode / Hermes)")
        return ""

    @property
    def port(self) -> int:
        p = urllib.parse.urlparse(self.base_url if "://" in self.base_url else "http://" + self.base_url)
        try:
            if p.port is not None:
                return p.port
        except ValueError:
            pass
        return 443 if p.scheme == "https" else 80

    @property
    def is_local(self) -> bool:
        p = urllib.parse.urlparse(self.base_url if "://" in self.base_url else "http://" + self.base_url)
        return (p.hostname or "") in ("127.0.0.1", "localhost", "0.0.0.0", "::1")


@dataclass
class RunDefaults:
    tier: str = "evals"             # evals | golden | perf | quality | preflight
    evals: list = field(default_factory=lambda: ["gsm8k", "ifeval"])
    golden_tasks: list = field(default_factory=list)   # empty = all 16
    eval_limit: int = 20
    max_output_tokens: int = 32768
    thinking: bool = False
    temperature: str = ""           # "" = gbench's default
    concurrency: int = 2
    suite_timeout: int = 3600
    perf_mode: str = "personal"     # personal | quick
    scenarios: list = field(default_factory=list)      # quality (GemmaClaw) scenarios
    shard: str = ""                 # optional --shard i/N
    skip_existing: bool = False
    runtime: str = "auto"           # auto | docker | host


# Built-in reusable gbench evaluation presets (extensible via Settings.presets in config.json)
PRESETS: dict[str, dict] = {
    "smoke": {
        "label": "Smoke (3 min)",
        "desc": "Golden Set + GSM8K(10) + IFEval(10) — fast gbench sanity check",
        "steps": [
            {"tier": "golden"},
            {"tier": "evals", "evals": ["gsm8k", "ifeval"], "eval_limit": 10},
        ],
    },
    "core": {
        "label": "Core ★",
        "desc": "Golden Set + GSM8K(20) + IFEval(20) + MMLU-Pro(20) + perf (--personal)",
        "steps": [
            {"tier": "golden"},
            {"tier": "evals", "evals": ["gsm8k", "ifeval", "mmlu_pro"], "eval_limit": 20},
            {"tier": "perf", "perf_mode": "personal"},
        ],
    },
    "coding": {
        "label": "Coding & Math",
        "desc": "Golden Set + CRUXEval(20) + GSM8K(20)",
        "steps": [
            {"tier": "golden"},
            {"tier": "evals", "evals": ["cruxeval", "gsm8k"], "eval_limit": 20},
        ],
    },
    "quant-shootout": {
        "label": "Quantization Check",
        "desc": "Compare models & quantizations: Golden + GSM8K(20) + IFEval(20) + perf",
        "steps": [
            {"tier": "golden"},
            {"tier": "evals", "evals": ["gsm8k", "ifeval"], "eval_limit": 20},
            {"tier": "perf", "perf_mode": "personal"},
        ],
    },
    "quality": {
        "label": "Quality Suite",
        "desc": "gbench --quality-only (GemmaClaw agentic QA scenarios)",
        "steps": [
            {"tier": "quality"},
        ],
    },
}


@dataclass
class Settings:
    endpoints: list = field(default_factory=list)
    active: str = ""                 # name of the endpoint being evaluated
    sandbox_memory_gb: int = 2       # RAM cap of each run's Docker container (harness only; LLM runs on host)
    sandbox_cpus: int = 0            # 0 = auto (half the cores, at most 4)
    docker_image: str = ""           # "" = gbench-tui/gbench:latest (built via `gbt docker build`)
    min_free_gb: float = 4.0         # refuse to start a container / llama-server if the host would drop below this
    results_dir: str = ""            # "" = ~/.local/share/gbench-tui/results
    reference_db: str = ""           # optional community/reference SQLite DB path for side-by-side comparison
    stop_server_on_exit: bool = True
    notify_on_finish: bool = True    # bell + OS notification when a run or batch ends
    on_complete_hook: str = ""       # optional shell hook run when a gbench run completes
    theme: str = "aurora"            # one of theme.THEME_ORDER
    presets: dict = field(default_factory=dict)  # user-saved custom presets
    plugin_dirs: list = field(default_factory=list)  # gbench eval-plugin folders
    gbench_env: dict = field(default_factory=dict)   # non-secret GBENCH_* env knobs passed to gbench
    run: RunDefaults = field(default_factory=RunDefaults)

    def all_presets(self) -> dict[str, dict]:
        merged = {k: dict(v) for k, v in PRESETS.items()}
        if isinstance(self.presets, dict):
            for k, v in self.presets.items():
                if isinstance(v, dict) and v.get("steps"):
                    merged[k] = v
        return merged

    # ---- helpers ----
    def endpoint(self, name: str | None = None) -> Endpoint | None:
        name = name or self.active
        return next((e for e in self.endpoints if e.name == name), None)

    def find_endpoint(self, query: str | None = None) -> Endpoint | None:
        """Look up an endpoint by exact name, or case-insensitive name / model / served_model_id."""
        if not query:
            return self.endpoint()
        exact = self.endpoint(query)
        if exact is not None:
            return exact
        low = str(query).strip().lower()
        for e in self.endpoints:
            if low in (
                (e.name or "").lower(),
                (e.model or "").lower(),
                (e.served_model_id or "").lower(),
            ):
                return e
        return None

    @property
    def results_path(self) -> Path:
        p = Path(self.results_dir).expanduser() if self.results_dir else Path.home() / ".local" / "share" / "gbench-tui" / "results"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def cpus(self) -> int:
        return self.sandbox_cpus or max(2, min(4, (os.cpu_count() or 4) // 2))


def _path() -> Path:
    return config_dir() / "config.json"


def _lock_path() -> Path:
    return config_dir() / "config.lock"


_THREAD_LOCK = threading.RLock()
_LOCK_DEPTH = threading.local()


@contextmanager
def _config_file_lock() -> Iterator[None]:
    """Cross-process + in-process re-entrant exclusive lock protecting `config.json`."""
    depth = getattr(_LOCK_DEPTH, "n", 0)
    with _THREAD_LOCK:
        if depth > 0:
            _LOCK_DEPTH.n = depth + 1
            try:
                yield
            finally:
                _LOCK_DEPTH.n = depth
            return
        lp = _lock_path()
        lp.parent.mkdir(parents=True, exist_ok=True)
        fh = lp.open("a+", encoding="utf-8")
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            _LOCK_DEPTH.n = 1
            try:
                yield
            finally:
                _LOCK_DEPTH.n = 0
                if fcntl is not None:
                    try:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
        finally:
            fh.close()


def default_endpoints() -> list:
    """Start with a clean endpoint list — users pass `--base-url` + `--model` directly or add saved aliases explicitly."""
    return []


def _parse_settings_dict(raw: dict) -> Settings:
    data = dict(raw)
    raw_eps = data.pop("endpoints", [])
    eps = []
    if isinstance(raw_eps, list):
        for e in raw_eps:
            if isinstance(e, dict) and e.get("name"):
                eps.append(Endpoint(**{k: v for k, v in e.items() if k in Endpoint.__dataclass_fields__}))
    raw_run = data.pop("run", {})
    run = RunDefaults(**{k: v for k, v in raw_run.items() if k in RunDefaults.__dataclass_fields__}) if isinstance(raw_run, dict) else RunDefaults()
    s = Settings(endpoints=eps, run=run, **{k: v for k, v in data.items() if k in Settings.__dataclass_fields__})
    if s.endpoints and s.active not in {e.name for e in s.endpoints}:
        s.active = s.endpoints[0].name
    elif not s.endpoints:
        s.active = ""
    return s


def load() -> Settings:
    p = _path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        with _config_file_lock():
            if p.is_file():
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        return _parse_settings_dict(raw)
                except (OSError, ValueError):
                    pass
            s = Settings(endpoints=default_endpoints())
            s.active = s.endpoints[0].name if s.endpoints else ""
            save(s)
            return s
    except (OSError, ValueError):
        # Never clobber an unreadable/corrupt user config.json; fall back in memory.
        s = Settings(endpoints=default_endpoints())
        s.active = s.endpoints[0].name if s.endpoints else ""
        return s
    if not isinstance(raw, dict):
        s = Settings(endpoints=default_endpoints())
        s.active = s.endpoints[0].name if s.endpoints else ""
        return s
    return _parse_settings_dict(raw)


def save(s: Settings) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(asdict(s), indent=2, ensure_ascii=False) + "\n"
    with _config_file_lock():
        fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=".config.", suffix=".tmp")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, p)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise


@contextmanager
def edit_settings() -> Iterator[Settings]:
    """Atomically load, mutate, and save `config.json` under a cross-process exclusive lock."""
    with _config_file_lock():
        s = load()
        yield s
        save(s)
