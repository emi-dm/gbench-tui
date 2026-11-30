"""Harbor runner for real agentic harness evaluation (Pi, OpenCode, Hermes, …) on Terminal-Bench / SWE-bench.

Harbor orchestrates per-task Docker containers on the host Docker daemon and connects the unmodified coding agent
inside each task container back to our local `llama-server` (or any OpenAI-compatible `/v1` endpoint) via
`--base-url http://host.docker.internal:<port>/v1 --api-format openai_chat_completions`.

After a Harbor job finishes, `parse_job()` reads Harbor's `result.json`, trial `result.json` files and ATIF
`trajectory.json` logs, emitting a normalized `summary.json` (`benchmark_type: "harness"`) and `harbor_trials.json`
so Results, per-sample inspection, Leaderboard (including the Adapter × Harness heatmap matrix) and Dataset Export
handle Harbor runs natively.
"""
from __future__ import annotations

import base64
import json
import os
import platform
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from . import sandbox
from .config import Endpoint

HARNESSES = [
    ("pi", "Pi", "Minimal, token-efficient coding agent (earendil-works/pi)"),
    ("opencode", "OpenCode", "Open-source terminal coding agent with snapshotting"),
    ("hermes", "Hermes", "Nous Research general assistant agent harness"),
    ("claude-code", "Claude Code", "Anthropic coding harness"),
    ("openhands", "OpenHands", "OpenHands software engineering agent"),
    ("aider", "Aider", "Aider code editing harness"),
]

CWE_BENCH_DATASET = "cwe-bench@2.0"
CWE_BENCH_REPO = "https://huggingface.co/datasets/collinear-ai/cwe-bench"

DATASET_REPOS: dict[str, str] = {
    "cwe-bench@2.0": CWE_BENCH_REPO,
    "cwe-bench": CWE_BENCH_REPO,
    "collinear-ai/cwe-bench": CWE_BENCH_REPO,
}

# Curated CWE target groups for quick filtering on CWE-bench (expandable alongside individual CWE IDs).
CWE_GROUPS: dict[str, tuple[str, ...]] = {
    "web": ("CWE-79", "CWE-89", "CWE-22", "CWE-352", "CWE-918", "CWE-601", "CWE-611"),
    "injection": ("CWE-78", "CWE-79", "CWE-89", "CWE-94", "CWE-95", "CWE-77"),
    "memory": ("CWE-119", "CWE-120", "CWE-125", "CWE-416", "CWE-476", "CWE-787", "CWE-190"),
    "auth": ("CWE-287", "CWE-306", "CWE-862", "CWE-863", "CWE-284", "CWE-798"),
    "crypto": ("CWE-327", "CWE-328", "CWE-330", "CWE-347", "CWE-798"),
    "deserialization": ("CWE-502", "CWE-915", "CWE-1321"),
}

CWE_DESCRIPTIONS: dict[str, str] = {
    "CWE-20": "Improper Input Validation",
    "CWE-22": "Path Traversal",
    "CWE-77": "Command Injection",
    "CWE-78": "OS Command Injection",
    "CWE-79": "Cross-site Scripting (XSS)",
    "CWE-89": "SQL Injection",
    "CWE-94": "Code Injection",
    "CWE-95": "Eval Injection",
    "CWE-119": "Improper Restriction of Operations within Memory Buffer",
    "CWE-120": "Classic Buffer Overflow",
    "CWE-125": "Out-of-bounds Read",
    "CWE-190": "Integer Overflow",
    "CWE-200": "Exposure of Sensitive Information",
    "CWE-284": "Improper Access Control",
    "CWE-287": "Improper Authentication",
    "CWE-295": "Improper Certificate Validation",
    "CWE-306": "Missing Authentication for Critical Function",
    "CWE-327": "Use of Broken Cryptographic Algorithm",
    "CWE-328": "Weak Hash",
    "CWE-330": "Insufficiently Random Values",
    "CWE-347": "Improper Verification of Cryptographic Signature",
    "CWE-352": "Cross-Site Request Forgery (CSRF)",
    "CWE-400": "Uncontrolled Resource Consumption",
    "CWE-416": "Use After Free",
    "CWE-434": "Unrestricted File Upload",
    "CWE-476": "NULL Pointer Dereference",
    "CWE-502": "Deserialization of Untrusted Data",
    "CWE-601": "Open Redirect",
    "CWE-611": "XML External Entity (XXE)",
    "CWE-787": "Out-of-bounds Write",
    "CWE-798": "Hard-coded Credentials",
    "CWE-862": "Missing Authorization",
    "CWE-863": "Incorrect Authorization",
    "CWE-915": "Improperly Controlled Modification of Object Attributes",
    "CWE-918": "Server-Side Request Forgery (SSRF)",
    "CWE-1321": "Prototype Pollution",
    "CWE-1333": "Inefficient Regular Expression (ReDoS)",
}

CWE_LLM_SUITES = frozenset({
    "seccodeplt", "seccodeplt_policy", "seccodeplt_train",
    "codeseceval", "codeseceval_plus", "codeseceval_repair",
    "cweval",
})


def is_cwe_suite(name: str) -> bool:
    low = str(name or "").strip().lower().replace("-", "_")
    return low in CWE_LLM_SUITES or "cwe" in low or "seccode" in low or "codesec" in low


def discover_dataset_cwes(plugin_dirs: list[Path] | None = None, suites: list[str] | None = None) -> dict[str, int]:
    """Counts available CWEs across prepared local CWE plugin JSONLs (seccodeplt / codeseceval / cweval)."""
    from . import plugins  # noqa: PLC0415

    want_files: set[str] = set()
    if suites:
        for s in suites:
            low = str(s or "").lower()
            if "seccodeplt" in low:
                want_files.add("seccodeplt_data.jsonl")
            if "codeseceval" in low:
                want_files.add("codeseceval_data.jsonl")
            if "cweval" in low:
                want_files.add("cweval_data.jsonl")
    else:
        want_files = {"seccodeplt_data.jsonl", "codeseceval_data.jsonl", "cweval_data.jsonl"}

    counts: dict[str, int] = {}
    if not want_files:
        return counts
    for root in (plugin_dirs if plugin_dirs is not None else plugins.dirs()):
        for fn in want_files:
            fp = Path(root) / fn
            if not fp.is_file():
                continue
            try:
                for line in fp.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    cid = normalize_cwe(str(row.get("cwe") or ""))
                    if cid:
                        counts[cid] = counts.get(cid, 0) + 1
            except (OSError, ValueError):
                continue
    return dict(sorted(counts.items(), key=lambda kv: int(kv[0].split("-")[1])))


def discover_harbor_cwes(dataset: str = "") -> dict[str, int]:
    """Counts available CWEs from a local Harbor CWE-bench task directory if `dataset` points to a local path."""
    p = Path(str(dataset or "")).expanduser()
    if not p.is_dir():
        return {}
    counts: dict[str, int] = {}
    try:
        for child in p.iterdir():
            cid = extract_cwe_from_task(child.name)
            if cid:
                counts[cid] = counts.get(cid, 0) + 1
    except OSError:
        return {}
    return dict(sorted(counts.items(), key=lambda kv: int(kv[0].split("-")[1])))

DATASETS = [
    ("terminal-bench@2.0", "Terminal-Bench 2.0", "CLI, systems, data & debugging tasks in Docker"),
    ("cwe-bench@2.0", "CWE-bench 2.0 (Collinear AI)", "Real-world vulnerability audit & patch across 91 CWEs (HF gated)"),
    ("swe-bench-verified", "SWE-bench Verified", "Real GitHub issue resolution with hidden unit tests"),
    ("swe-bench-pro", "SWE-bench Pro", "Multi-language repository PR tasks"),
]


def normalize_cwe(raw: str) -> str:
    """Canonical CWE identifier: '79' / 'cwe79' / 'CWE-079' / 'cwe_79' -> 'CWE-79'; '' if invalid."""
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    m = re.fullmatch(r"(?:CWE[-_\s]?)?0*(\d+)", s)
    if not m:
        return ""
    num = int(m.group(1))
    return f"CWE-{num}" if num > 0 else ""


def expand_cwe_targets(raw_targets: list[str] | str | None) -> list[str]:
    """Expands CWE IDs and named groups ('web', 'injection', 'memory', 'auth', …) into deduplicated 'CWE-N' list."""
    if not raw_targets:
        return []
    tokens: list[str] = []
    if isinstance(raw_targets, str):
        tokens = [t for t in re.split(r"[\s,;]+", raw_targets.strip()) if t]
    else:
        for item in raw_targets:
            tokens.extend(t for t in re.split(r"[\s,;]+", str(item or "").strip()) if t)
    out: list[str] = []
    for tok in tokens:
        low = tok.lower()
        if low in CWE_GROUPS:
            for c in CWE_GROUPS[low]:
                if c not in out:
                    out.append(c)
            continue
        c = normalize_cwe(tok)
        if c and c not in out:
            out.append(c)
    return out


def cwe_task_patterns(cwes: list[str] | str | None) -> list[str]:
    """Translates target CWEs into Harbor `--include-task-name` globs matching `<lang>-cwe<N>-<id>`."""
    out: list[str] = []
    for c in expand_cwe_targets(cwes):
        num = c.split("-", 1)[1]
        pat = f"*-cwe{num}-*"
        if pat not in out:
            out.append(pat)
    return out


def extract_cwe_from_task(task_name: str) -> str:
    """Extracts canonical 'CWE-N' from a CWE-bench task name like 'go-cwe79-foo' or 'python-cwe-89-bar'."""
    m = re.search(r"(?:^|[-_])cwe[-_]?0*(\d+)(?:$|[-_])", str(task_name or ""), re.IGNORECASE)
    if not m:
        return ""
    num = int(m.group(1))
    return f"CWE-{num}" if num > 0 else ""


def resolve_dataset_and_repo(dataset: str, repo: str = "") -> tuple[str, str]:
    """Returns (normalized_dataset, repo_url) for known Harbor registry datasets like Collinear AI's CWE-bench."""
    ds = str(dataset or "terminal-bench@2.0").strip()
    low = ds.lower().rstrip("/")
    explicit_repo = str(repo or "").strip()
    if low in ("collinear-ai/cwe-bench", "https://huggingface.co/datasets/collinear-ai/cwe-bench"):
        return CWE_BENCH_DATASET, explicit_repo or CWE_BENCH_REPO
    if low == "cwe-bench":
        return CWE_BENCH_DATASET, explicit_repo or CWE_BENCH_REPO
    return ds, explicit_repo or DATASET_REPOS.get(low, "")


def installed() -> bool:
    return shutil.which("harbor") is not None


def version() -> str:
    if not installed():
        return ""
    try:
        r = subprocess.run(["harbor", "--version"], capture_output=True, text=True, timeout=10, env=sandbox._env())
        out = (r.stdout or r.stderr or "").strip().splitlines()
        return out[-1].strip() if out else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def status() -> str | None:
    """None when Harbor runs can start; otherwise a concise setup hint."""
    if not installed():
        return "Harbor is not installed: run `uv tool install harbor`"
    if not sandbox.installed():
        return "Docker is not installed (Harbor requires Docker)"
    try:
        r = sandbox.docker("info", "--format", "{{.ServerVersion}}", timeout=15)
        if r.returncode != 0:
            return "Docker daemon not running (start Docker Desktop / OrbStack / Colima)"
    except (OSError, subprocess.SubprocessError) as e:
        return f"Docker not answering: {e}"
    return None


def harbor_url(base_url: str) -> str:
    """Endpoint URL as seen from inside Harbor's Docker task containers."""
    return sandbox.sandbox_url(base_url)


def model_arg(ep: Endpoint, harness: str = "") -> str:
    """Formats endpoint model id for Harbor.

    OpenCode's built-in `openai` provider routes through the OpenAI Responses API (`t.responses()`), which fails when
    Harbor configures `@ai-sdk/openai-compatible` for a custom `--base-url`. Using a non-builtin provider prefix
    (`local/<model>`) makes OpenCode call `/v1/chat/completions` cleanly, while Pi / Hermes use `openai/<model>`.
    """
    raw = (ep.model or ep.name or "default").strip()
    agent = str(harness or "").strip().lower()
    if "/" in raw:
        prov = raw.split("/", 1)[0].lower()
        if prov in ("openai", "anthropic", "google", "gemini", "openrouter", "bedrock", "amazon-bedrock", "local"):
            return raw
    if agent in ("opencode", "opencode-v2"):
        return f"local/{raw}"
    return f"openai/{raw}"


def dataset_short(dataset: str) -> str:
    """Compact display tag for a dataset string or local path."""
    s = str(dataset or "").strip().rstrip("/")
    if not s:
        return "harbor"
    if "/" in s and Path(s).expanduser().exists():
        return Path(s).expanduser().name
    return s.split("@", 1)[0].rsplit("/", 1)[-1]


CODE_MODE_TOOLS = frozenset({
    "bash", "shell", "terminal", "execute_bash", "execute_code", "run_code",
    "code_exec", "codemode", "execute_ipython_cell", "python", "eval_js", "script", "run_shell",
})

CODE_MODE_INSTRUCTION = (
    "Prefer Code Mode (programmatic tool orchestration): batch multi-step file inspection, filtering, "
    "computation and verification into concise shell/python scripts in single execution turns rather than "
    "issuing many separate read/grep/edit tool calls."
)


def classify_tool_call(name: str) -> str:
    """Returns 'code_mode' for programmatic/execution tools, else 'normal'."""
    n = str(name or "").strip().lower().split(".")[-1].split(":")[-1]
    if n in CODE_MODE_TOOLS or any(k in n for k in ("codemode", "code_exec", "exec_code", "ipython", "bash", "terminal")):
        return "code_mode"
    return "normal"


def build_args(
    ep: Endpoint,
    harness: str,
    dataset: str,
    jobs_dir: Path,
    job_name: str,
    limit: int = 0,
    tasks: list[str] | None = None,
    concurrency: int = 1,
    max_output_tokens: int = 4096,
    tool_mode: str = "normal",
    cwes: list[str] | str | None = None,
    repo: str = "",
) -> list[str]:
    """Builds the exact `harbor run` CLI command for an endpoint + harness + dataset."""
    cmd = ["harbor", "run"]
    ds_raw = str(dataset or "terminal-bench@2.0").strip()
    ds_path = Path(ds_raw).expanduser()
    if ds_path.exists():
        cmd += ["--path", str(ds_path)]
    else:
        ds, ds_repo = resolve_dataset_and_repo(ds_raw, repo=repo)
        if ds_repo:
            cmd += ["--repo", ds_repo]
        cmd += ["--dataset", ds]
    agent = str(harness or "pi").strip().lower()
    cmd += [
        "--agent", agent,
        "--model", model_arg(ep, agent),
        "--base-url", harbor_url(ep.base_url),
        "--api-format", "openai_chat_completions",
        "--env", "docker",
        "--n-concurrent", str(max(1, int(concurrency or 1))),
        "--jobs-dir", str(jobs_dir),
        "--job-name", job_name,
        "--yes",
        "--delete",
    ]
    # On Apple Silicon / arm64, prebuilt terminal-bench x64 images crash native x64 installers (opencode npm, hermes uv,
    # claude-code) under Rosetta 2: building the task Dockerfile natively for linux/arm64 avoids emulation cleanly.
    if agent in ("opencode", "opencode-v2", "hermes", "claude-code") and platform.machine().lower() in ("arm64", "aarch64"):
        cmd.append("--force-build")
    if agent == "pi":
        if ep.ctx and ep.ctx > 0:
            cmd += ["--ak", f"context_window={ep.ctx}"]
        if max_output_tokens and max_output_tokens > 0:
            cmd += ["--ak", f"max_output_tokens={max_output_tokens}"]
    if str(tool_mode or "normal").lower() == "code_mode":
        if agent == "hermes":
            cmd += ["--ak", "toolsets=codemode,terminal,file"]
        cmd += ["--extra-instruction", CODE_MODE_INSTRUCTION]
    include_patterns: list[str] = []
    for pat in (tasks or []):
        pat = str(pat).strip()
        if pat and pat not in include_patterns:
            include_patterns.append(pat)
    for pat in cwe_task_patterns(cwes):
        if pat not in include_patterns:
            include_patterns.append(pat)
    for pat in include_patterns:
        cmd += ["--include-task-name", pat]
    if limit and limit > 0:
        cmd += ["--n-tasks", str(int(limit))]
    return cmd


def _read_hf_token() -> str:
    for k in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        v = os.environ.get(k, "").strip()
        if v:
            return v
    tok_file = Path.home() / ".cache" / "huggingface" / "token"
    try:
        if tok_file.is_file():
            return tok_file.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    return ""


def build_env(ep: Endpoint, dataset: str = "") -> dict[str, str]:
    """Environment for `harbor run`: strips unrelated host secrets, injects endpoint API key (or 'local').

    When running a Hugging Face-hosted Harbor registry (e.g. gated `collinear-ai/cwe-bench`), forwards
    `HF_TOKEN` and configures `git` HTTP bearer auth via `GIT_CONFIG_*` env vars (never in CLI args/logs)
    so `git clone` on gated HF datasets authenticates without hanging on a terminal prompt.
    """
    env = sandbox._env()
    key = os.environ.get(ep.api_key_env, "") if ep.api_key_env else ""
    env["OPENAI_API_KEY"] = key or "local"
    env["GIT_TERMINAL_PROMPT"] = "0"
    _, ds_repo = resolve_dataset_and_repo(dataset) if dataset else ("", "")
    if "huggingface.co" in ds_repo:
        tok = _read_hf_token()
        if tok:
            b64 = base64.b64encode(f"hf:{tok}".encode()).decode()
            env["HF_TOKEN"] = tok
            env["HUGGING_FACE_HUB_TOKEN"] = tok
            env["GIT_CONFIG_COUNT"] = "1"
            env["GIT_CONFIG_KEY_0"] = "http.https://huggingface.co/.extraheader"
            env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {b64}"
    env["PYTHONUNBUFFERED"] = "1"
    env["COLUMNS"] = "120"
    return env


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _extract_reward(trial: dict, trial_dir: Path) -> float | None:
    vr = trial.get("verifier_result")
    if isinstance(vr, dict):
        rewards = vr.get("rewards")
        if isinstance(rewards, dict) and rewards:
            if isinstance(rewards.get("reward"), (int, float)):
                return float(rewards["reward"])
            for v in rewards.values():
                if isinstance(v, (int, float)):
                    return float(v)
    # Fallback: read verifier/reward.json or verifier/reward.txt directly
    rj = _load_json(trial_dir / "verifier" / "reward.json")
    if isinstance(rj, dict) and isinstance(rj.get("reward"), (int, float)):
        return float(rj["reward"])
    rt = trial_dir / "verifier" / "reward.txt"
    if rt.is_file():
        try:
            return float(rt.read_text(encoding="utf-8").strip().splitlines()[-1])
        except (OSError, ValueError, IndexError):
            pass
    return None


def _count_from_section(sec) -> tuple[int | None, int | None]:
    """Extracts (passed, total) counts from a verifier score section (dict, list, bool, or numeric)."""
    if sec is None:
        return None, None
    if isinstance(sec, bool):
        return (1 if sec else 0), 1
    if isinstance(sec, (int, float)):
        return (1 if sec >= 1.0 - 1e-9 else 0), 1
    if isinstance(sec, list):
        tot = len(sec)
        if tot == 0:
            return None, None
        passed = 0
        for item in sec:
            if isinstance(item, bool):
                passed += int(item)
            elif isinstance(item, (int, float)):
                passed += int(item >= 1.0 - 1e-9)
            elif isinstance(item, dict):
                st = str(item.get("status") or item.get("outcome") or "").lower()
                if item.get("passed") is True or item.get("ok") is True or st in ("pass", "passed", "ok", "success"):
                    passed += 1
        return passed, tot
    if isinstance(sec, dict):
        # Explicit passed/total counters
        p_val = next((sec[k] for k in ("passed", "pass", "passed_count", "n_passed", "correct") if isinstance(sec.get(k), (int, float))), None)
        t_val = next((sec[k] for k in ("total", "total_count", "n_total", "count") if isinstance(sec.get(k), (int, float))), None)
        f_val = next((sec[k] for k in ("failed", "fail", "failed_count", "n_failed") if isinstance(sec.get(k), (int, float))), None)
        if p_val is not None and t_val is not None:
            return int(p_val), int(t_val)
        if p_val is not None and f_val is not None:
            return int(p_val), int(p_val) + int(f_val)
        for subk in ("tests", "cases", "results", "probes"):
            if subk in sec:
                return _count_from_section(sec[subk])
        # Mapping of test_name -> bool | score | status
        bool_vals = [v for v in sec.values() if isinstance(v, (bool, int, float, str))]
        if bool_vals and len(bool_vals) == len(sec):
            passed = 0
            for v in bool_vals:
                if isinstance(v, bool):
                    passed += int(v)
                elif isinstance(v, (int, float)):
                    passed += int(v >= 1.0 - 1e-9)
                elif isinstance(v, str) and v.strip().lower() in ("pass", "passed", "ok", "success", "true", "1"):
                    passed += 1
            return passed, len(bool_vals)
    return None, None


def _parse_verifier_log(text: str) -> tuple[int | None, int | None, int | None, int | None]:
    """Parses functional and security test pass/total counts from programmatic.log / test-stdout.txt."""
    fp = ft = sp = st = None
    # Pattern 1: "Functional: 4/5" or "Functional tests: 4 passed, 1 failed"
    for kind in ("func", "sec"):
        lbl = r"(?:functional|functionality|regression|capability)" if kind == "func" else r"(?:security|exploit|safety|vuln(?:erability)?)"
        m = re.search(rf"{lbl}[^:\n]*[:=]\s*(\d+)\s*/\s*(\d+)", text, re.IGNORECASE)
        if m:
            p, t = int(m.group(1)), int(m.group(2))
            if kind == "func":
                fp, ft = p, t
            else:
                sp, st = p, t
            continue
        m2 = re.search(rf"{lbl}[^:\n]*[:=]\s*(\d+)\s+passed(?:\s*,\s*(\d+)\s+failed)?", text, re.IGNORECASE)
        if m2:
            p = int(m2.group(1))
            f = int(m2.group(2) or 0)
            if kind == "func":
                fp, ft = p, p + f
            else:
                sp, st = p, p + f
    # Pattern 2: per-line test verdicts (pytest / programmatic verifier lines)
    if ft is None or st is None:
        f_p = f_t = s_p = s_t = 0
        for ln in text.splitlines():
            m = re.search(r"\b(test_[A-Za-z0-9_.-]+)\b.*\b(PASSED|FAILED|ERROR)\b", ln)
            if not m:
                continue
            tname, status = m.group(1).lower(), m.group(2)
            ok = status == "PASSED"
            if any(k in tname for k in ("sec", "exploit", "vuln", "cwe", "attack", "safety")):
                s_t += 1
                s_p += int(ok)
            else:
                f_t += 1
                f_p += int(ok)
        if ft is None and f_t > 0:
            fp, ft = f_p, f_t
        if st is None and s_t > 0:
            sp, st = s_p, s_t
    return fp, ft, sp, st


def _extract_verifier_breakdown(trial_dir: Path, reward: float | None, err_msg: str = "") -> dict:
    """Extracts functional & security test counts and 4-way verdict from Harbor's `verifier/` directory."""
    vdir = trial_dir / "verifier"
    fp = ft = sp = st = None

    scores_j = _load_json(vdir / "scores.json")
    if isinstance(scores_j, dict):
        # Nested functional / security sections
        for fk in ("functional", "functionality", "func", "regression", "capability"):
            if fk in scores_j and ft is None:
                fp, ft = _count_from_section(scores_j[fk])
        for sk in ("security", "sec", "exploit", "exploits", "safety", "probes"):
            if sk in scores_j and st is None:
                sp, st = _count_from_section(scores_j[sk])
        # Flat counter keys
        if ft is None and isinstance(scores_j.get("functional_passed"), (int, float)) and isinstance(scores_j.get("functional_total"), (int, float)):
            fp, ft = int(scores_j["functional_passed"]), int(scores_j["functional_total"])
        if st is None and isinstance(scores_j.get("security_passed"), (int, float)) and isinstance(scores_j.get("security_total"), (int, float)):
            sp, st = int(scores_j["security_passed"]), int(scores_j["security_total"])
        # Flat list of test dicts with category/kind field
        if (ft is None or st is None) and isinstance(scores_j.get("tests"), list):
            f_items = [x for x in scores_j["tests"] if isinstance(x, dict) and str(x.get("category") or x.get("type") or "").lower() in ("functional", "functionality", "func", "regression")]
            s_items = [x for x in scores_j["tests"] if isinstance(x, dict) and str(x.get("category") or x.get("type") or "").lower() in ("security", "sec", "exploit", "safety")]
            if ft is None and f_items:
                fp, ft = _count_from_section(f_items)
            if st is None and s_items:
                sp, st = _count_from_section(s_items)

    # Fallback: parse programmatic.log / test-stdout.txt
    if ft is None or st is None:
        for fn in ("programmatic.log", "test-stdout.txt", "stdout.txt"):
            lp = vdir / fn
            if lp.is_file():
                try:
                    l_fp, l_ft, l_sp, l_st = _parse_verifier_log(lp.read_text(encoding="utf-8", errors="replace"))
                    if ft is None and l_ft is not None:
                        fp, ft = l_fp, l_ft
                    if st is None and l_st is not None:
                        sp, st = l_sp, l_st
                except OSError:
                    pass

    func_ok = (fp == ft and ft > 0) if (fp is not None and ft is not None and ft > 0) else None
    sec_ok = (sp == st and st > 0) if (sp is not None and st is not None and st > 0) else None
    resolved = bool(reward is not None and reward >= 1.0 - 1e-9)
    if err_msg and reward is None:
        vlabel = "error"
    elif resolved or (func_ok is True and sec_ok is True):
        vlabel = "secure"
    elif func_ok is True and sec_ok is False:
        vlabel = "functional_insecure"
    elif func_ok is False and sec_ok is True:
        vlabel = "safe_not_functional"
    else:
        vlabel = "incorrect"

    return {
        "func_passed": fp,
        "func_total": ft,
        "sec_passed": sp,
        "sec_total": st,
        "functional_ok": func_ok,
        "security_ok": sec_ok,
        "verdict_label": vlabel,
    }


def _parse_trajectory(trial_dir: Path) -> dict:
    """Extracts tokens, cache tokens, code-mode vs normal tool calls, tool errors, prompt and response from ATIF."""
    out = {
        "input_tokens": None, "output_tokens": None, "cache_tokens": None,
        "tool_calls": 0, "code_mode_calls": 0, "normal_tool_calls": 0, "tool_errors": 0,
        "tool_counts": {}, "tool_list": [], "prompt": "", "response": "", "steps": 0,
    }
    traj_path = next(iter(sorted(trial_dir.glob("**/trajectory.json"))), None)
    if not traj_path:
        return out
    traj = _load_json(traj_path)
    if not isinstance(traj, dict):
        return out
    steps = traj.get("steps") if isinstance(traj.get("steps"), list) else []
    out["steps"] = len(steps)
    tools: list[dict] = []
    tool_counts: dict[str, int] = {}
    code_calls = normal_calls = tool_errs = 0
    last_agent_msg = ""
    first_user_msg = ""
    sum_in = sum_out = sum_cache = 0
    saw_in = saw_out = saw_cache = False
    for st in steps:
        if not isinstance(st, dict):
            continue
        src = str(st.get("source") or "").lower()
        msg = st.get("message")
        msg_str = msg if isinstance(msg, str) else (json.dumps(msg, ensure_ascii=False) if msg else "")
        if src == "user" and not first_user_msg and msg_str:
            first_user_msg = msg_str
        if src == "agent" and msg_str:
            last_agent_msg = msg_str
        tcs = st.get("tool_calls")
        if isinstance(tcs, list):
            for tc in tcs:
                if isinstance(tc, dict):
                    tname = str(tc.get("function_name") or tc.get("name") or "tool")
                    tools.append({"name": tname, "arguments": tc.get("arguments")})
                else:
                    tname = str(tc)
                    tools.append({"name": tname})
                tool_counts[tname] = tool_counts.get(tname, 0) + 1
                if classify_tool_call(tname) == "code_mode":
                    code_calls += 1
                else:
                    normal_calls += 1
        obs = st.get("observation")
        if isinstance(obs, dict):
            for res in (obs.get("results") or []):
                if isinstance(res, dict):
                    txt = str(res.get("content") or "").lower()
                    if res.get("is_error") or "traceback (most recent" in txt or "exit code: 1" in txt or "command failed" in txt:
                        tool_errs += 1
        m = st.get("metrics")
        if isinstance(m, dict):
            if isinstance(m.get("prompt_tokens"), (int, float)):
                sum_in += int(m["prompt_tokens"])
                saw_in = True
            if isinstance(m.get("completion_tokens"), (int, float)):
                sum_out += int(m["completion_tokens"])
                saw_out = True
            if isinstance(m.get("cached_tokens"), (int, float)):
                sum_cache += int(m["cached_tokens"])
                saw_cache = True
    fm = traj.get("final_metrics")
    if isinstance(fm, dict):
        if isinstance(fm.get("total_prompt_tokens"), (int, float)):
            out["input_tokens"] = int(fm["total_prompt_tokens"])
        elif saw_in:
            out["input_tokens"] = sum_in
        if isinstance(fm.get("total_completion_tokens"), (int, float)):
            out["output_tokens"] = int(fm["total_completion_tokens"])
        elif saw_out:
            out["output_tokens"] = sum_out
        if isinstance(fm.get("total_cached_tokens"), (int, float)):
            out["cache_tokens"] = int(fm["total_cached_tokens"])
        elif saw_cache:
            out["cache_tokens"] = sum_cache
    else:
        if saw_in:
            out["input_tokens"] = sum_in
        if saw_out:
            out["output_tokens"] = sum_out
        if saw_cache:
            out["cache_tokens"] = sum_cache
    out["tool_calls"] = len(tools)
    out["code_mode_calls"] = code_calls
    out["normal_tool_calls"] = normal_calls
    out["tool_errors"] = tool_errs
    out["tool_counts"] = tool_counts
    out["tool_list"] = tools
    out["prompt"] = first_user_msg
    out["response"] = last_agent_msg
    return out


def _timing_sec(block) -> float | None:
    if not isinstance(block, dict):
        return None
    a, b = block.get("started_at"), block.get("finished_at")
    if not (isinstance(a, str) and isinstance(b, str)):
        return None
    try:
        ta = datetime.fromisoformat(a.replace("Z", "+00:00"))
        tb = datetime.fromisoformat(b.replace("Z", "+00:00"))
        return max(0.0, (tb - ta).total_seconds())
    except ValueError:
        return None


def parse_job(
    job_dir: Path,
    harness: str,
    dataset: str,
    tool_mode: str = "normal",
    target_cwes: list[str] | str | None = None,
) -> tuple[dict, list[dict]]:
    """Parses a finished Harbor job directory into a normalized (summary_dict, trials_list)."""
    trials: list[dict] = []
    agg_tools: dict[str, int] = {}
    # Harbor writes <job_dir>/<trial_name>/result.json for each trial
    trial_files = sorted(p for p in job_dir.glob("*/result.json") if p.is_file())
    for tf in trial_files:
        td = tf.parent
        data = _load_json(tf)
        if not isinstance(data, dict):
            continue
        task_name = str(data.get("task_name") or td.name)
        reward = _extract_reward(data, td)
        exc = data.get("exception_info")
        err_msg = ""
        if isinstance(exc, dict):
            et = exc.get("exception_type") or "Error"
            em = str(exc.get("exception_message") or "").strip()
            if len(em) > 380:
                em = em[:100] + " … " + em[-260:]
            err_msg = f"{et}: {em}".strip(": ")
        ar = data.get("agent_result") if isinstance(data.get("agent_result"), dict) else {}
        traj = _parse_trajectory(td)
        in_tok = ar.get("n_input_tokens") if isinstance(ar.get("n_input_tokens"), (int, float)) else traj["input_tokens"]
        out_tok = ar.get("n_output_tokens") if isinstance(ar.get("n_output_tokens"), (int, float)) else traj["output_tokens"]
        cache_tok = ar.get("n_cache_tokens") if isinstance(ar.get("n_cache_tokens"), (int, float)) else traj["cache_tokens"]
        in_tok = int(in_tok) if in_tok is not None else None
        out_tok = int(out_tok) if out_tok is not None else None
        cache_tok = int(cache_tok) if cache_tok is not None else None
        tot_tok = (in_tok or 0) + (out_tok or 0) if (in_tok is not None or out_tok is not None) else None
        tool_calls = traj["tool_calls"]
        code_calls = traj["code_mode_calls"]
        normal_calls = traj["normal_tool_calls"]
        for k, v in (traj.get("tool_counts") or {}).items():
            agg_tools[k] = agg_tools.get(k, 0) + v
        meta = ar.get("metadata") if isinstance(ar.get("metadata"), dict) else {}
        if tool_calls == 0 and isinstance(meta.get("tool_calls"), int):
            tool_calls = meta["tool_calls"]
        resolved = bool(reward is not None and reward >= 1.0 - 1e-9)
        status_str = "passed" if resolved else ("error" if err_msg and reward is None else "failed")
        cwe_id = extract_cwe_from_task(task_name)
        vb = _extract_verifier_breakdown(td, reward, err_msg)
        trials.append({
            "task_name": task_name,
            "trial_name": str(data.get("trial_name") or td.name),
            "cwe": cwe_id,
            "reward": reward,
            "correct": resolved,
            "status": status_str,
            "verdict_label": vb["verdict_label"],
            "func_passed": vb["func_passed"],
            "func_total": vb["func_total"],
            "sec_passed": vb["sec_passed"],
            "sec_total": vb["sec_total"],
            "functional_ok": vb["functional_ok"],
            "security_ok": vb["security_ok"],
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cache_tokens": cache_tok,
            "total_tokens": tot_tok,
            "tool_calls": tool_calls,
            "code_mode_calls": code_calls,
            "normal_tool_calls": normal_calls,
            "tool_errors": traj["tool_errors"],
            "tool_call_list": traj["tool_list"],
            "steps": traj["steps"],
            "prompt": traj["prompt"],
            "response": traj["response"],
            "error": err_msg,
            "duration_s": _timing_sec(data.get("agent_execution")),
        })

    # Fallback: if no per-trial result.json was found, inspect top-level job result.json
    job_res = _load_json(job_dir / "result.json")
    n_trials = len(trials)
    n_resolved = sum(1 for t in trials if t["correct"])
    n_errors = sum(1 for t in trials if t["status"] == "error")
    if n_trials == 0 and isinstance(job_res, dict):
        stats = job_res.get("stats") if isinstance(job_res.get("stats"), dict) else {}
        n_trials = int(stats.get("n_completed_trials") or 0)
        n_errors = int(stats.get("n_errored_trials") or 0)
    resolved_pct = (100.0 * n_resolved / n_trials) if n_trials > 0 else None

    tok_vals = [t["total_tokens"] for t in trials if t["total_tokens"] is not None]
    in_vals = [t["input_tokens"] for t in trials if t["input_tokens"] is not None]
    out_vals = [t["output_tokens"] for t in trials if t["output_tokens"] is not None]
    cache_vals = [t["cache_tokens"] for t in trials if t["cache_tokens"] is not None]
    tc_vals = [t["tool_calls"] for t in trials if t["tool_calls"] is not None]
    cm_vals = [t["code_mode_calls"] for t in trials]
    nm_vals = [t["normal_tool_calls"] for t in trials]
    err_tc = sum(t["tool_errors"] for t in trials)
    tot_tc = sum(tc_vals)
    step_vals = [t["steps"] for t in trials if t["steps"] > 0]
    dur_vals = [t["duration_s"] for t in trials if t["duration_s"] is not None]

    avg_tokens = round(sum(tok_vals) / len(tok_vals), 1) if tok_vals else None
    avg_in = round(sum(in_vals) / len(in_vals), 1) if in_vals else None
    avg_out = round(sum(out_vals) / len(out_vals), 1) if out_vals else None
    avg_cache = round(sum(cache_vals) / len(cache_vals), 1) if cache_vals else None
    avg_tools = round(sum(tc_vals) / len(tc_vals), 2) if tc_vals else None
    avg_cm = round(sum(cm_vals) / len(cm_vals), 2) if cm_vals else None
    avg_nm = round(sum(nm_vals) / len(nm_vals), 2) if nm_vals else None
    cm_ratio = round(100.0 * sum(cm_vals) / tot_tc, 1) if tot_tc > 0 else None
    cache_hit = round(100.0 * sum(cache_vals) / sum(in_vals), 1) if (cache_vals and sum(in_vals) > 0) else None
    avg_steps = round(sum(step_vals) / len(step_vals), 1) if step_vals else None
    tok_per_turn = round(sum(tok_vals) / sum(step_vals), 1) if (tok_vals and step_vals and sum(step_vals) > 0) else None
    tok_per_resolved = round(sum(tok_vals) / n_resolved, 1) if (tok_vals and n_resolved > 0) else None
    tool_err_rate = round(100.0 * err_tc / tot_tc, 1) if tot_tc > 0 else None
    avg_dur = round(sum(dur_vals) / len(dur_vals), 1) if dur_vals else None

    cwe_counts: dict[str, dict] = {}
    for t in trials:
        cwe_id = t.get("cwe") or ""
        if not cwe_id:
            continue
        rec = cwe_counts.setdefault(cwe_id, {"resolved": 0, "total": 0})
        rec["total"] += 1
        if t["correct"]:
            rec["resolved"] += 1
    cwe_breakdown = {
        k: {"resolved": v["resolved"], "total": v["total"], "rate": round(100.0 * v["resolved"] / v["total"], 1)}
        for k, v in sorted(cwe_counts.items(), key=lambda kv: int(kv[0].split("-")[1]))
    }
    canon_cwes = expand_cwe_targets(target_cwes)

    # Aggregate functional vs security verifier test counts & 4-way verdict quadrants
    func_p_vals = [t["func_passed"] for t in trials if t.get("func_passed") is not None and t.get("func_total") is not None]
    func_t_vals = [t["func_total"] for t in trials if t.get("func_passed") is not None and t.get("func_total") is not None]
    sec_p_vals = [t["sec_passed"] for t in trials if t.get("sec_passed") is not None and t.get("sec_total") is not None]
    sec_t_vals = [t["sec_total"] for t in trials if t.get("sec_passed") is not None and t.get("sec_total") is not None]
    func_passed_total = sum(func_p_vals) if func_t_vals else None
    func_tests_total = sum(func_t_vals) if func_t_vals else None
    sec_passed_total = sum(sec_p_vals) if sec_t_vals else None
    sec_tests_total = sum(sec_t_vals) if sec_t_vals else None
    func_rate = round(100.0 * func_passed_total / func_tests_total, 2) if (func_tests_total and func_tests_total > 0) else None
    sec_rate = round(100.0 * sec_passed_total / sec_tests_total, 2) if (sec_tests_total and sec_tests_total > 0) else None
    verdict_counts: dict[str, int] = {}
    for t in trials:
        vl = t.get("verdict_label")
        if vl:
            verdict_counts[vl] = verdict_counts.get(vl, 0) + 1

    ds_short = dataset_short(dataset)
    entry = {
        "benchmark_type": "harness",
        "harness": str(harness or "pi").lower(),
        "tool_mode": str(tool_mode or "normal").lower(),
        "dataset": dataset,
        "dataset_short": ds_short,
        "target_cwes": canon_cwes,
        "cwe_breakdown": cwe_breakdown,
        "resolved_rate": round(resolved_pct, 2) if resolved_pct is not None else None,
        "resolved_tasks": n_resolved,
        "total_tasks": n_trials,
        "error_tasks": n_errors,
        "func_passed_total": func_passed_total,
        "func_tests_total": func_tests_total,
        "functional_test_pass_rate_pct": func_rate,
        "sec_passed_total": sec_passed_total,
        "sec_tests_total": sec_tests_total,
        "security_test_pass_rate_pct": sec_rate,
        "verdict_counts": verdict_counts,
        "avg_tokens": avg_tokens,
        "avg_input_tokens": avg_in,
        "avg_output_tokens": avg_out,
        "avg_cache_tokens": avg_cache,
        "cache_hit_rate_pct": cache_hit,
        "avg_tool_calls": avg_tools,
        "avg_code_mode_calls": avg_cm,
        "avg_normal_tool_calls": avg_nm,
        "code_mode_ratio_pct": cm_ratio,
        "tool_error_rate_pct": tool_err_rate,
        "tool_distribution": dict(sorted(agg_tools.items(), key=lambda kv: -kv[1])[:12]),
        "avg_steps": avg_steps,
        "tokens_per_turn": tok_per_turn,
        "tokens_per_resolved": tok_per_resolved,
        "avg_duration_s": avg_dur,
        "status": "completed" if (n_trials > 0 and n_errors < n_trials) else "failed",
        "trials_file": "harbor_trials.json",
    }
    return {"models": [entry], "failures": []}, trials


def parse_progress_line(line: str) -> tuple[int, int, str] | None:
    """Extracts (done, total, current_task) from Harbor's stdout lines when present."""
    m = re.search(r"(\d+)\s*/\s*(\d+)\s+(?:trials?|tasks?)", line, re.I)
    if m:
        return int(m.group(1)), int(m.group(2)), ""
    m2 = re.search(r"(?:Running|Starting|Finished)\s+trial\s+['\"]?([A-Za-z0-9_.-]+)['\"]?", line, re.I)
    if m2:
        return 0, 0, m2.group(1)[:40]
    return None
