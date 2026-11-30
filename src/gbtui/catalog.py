"""What gbench can run: eval suites by pillar, the Golden Set, and each suite's own documentation.

Two sources, both gbench's own: the catalog dumped by gbench inside the Docker container when the image is built
(~/.config/gbench-tui/catalog.json: suites, pillars, [tools] flag, Golden Set tasks) and the docs of the pinned
checkout (docs/eval-suites.md table for titles and descriptions, docs/evals/<suite>.md for the full card).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from . import plugins
from .config import cache_dir, config_dir

# Suites that work on a laptop against a small local model: no Docker image to build, no judge key, short prompts.
LIGHT = ["gsm8k", "ifeval", "mmlu_pro", "gpqa_diamond", "causalbench", "arc_agi", "imo_answer_bench", "mmlu_redux",
         "multilingual_mmlu", "cruxeval"]


def src_dir() -> Path:
    return cache_dir() / "gbench-src"


@lru_cache(maxsize=1)
def _table() -> dict:
    """docs/eval-suites.md: {suite: {'pillar', 'title', 'description', 'options'}}"""
    p = src_dir() / "docs" / "eval-suites.md"
    out, pillar = {}, ""
    try:
        text = p.read_text()
    except OSError:
        return out
    for line in text.splitlines():
        if not line.startswith("|") or "Suite ID" in line or line.startswith("| :"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4:
            continue
        m = re.match(r"\*\*\d+\.\s*(.+?)\*\*", cells[0])
        if m:
            pillar = m.group(1)
        sid = re.search(r"`([a-z0-9_]+)`", cells[1])
        if not sid:
            continue
        desc = re.sub(r"\(\[Setup Guide\]\([^)]*\)\)", "", cells[3]).strip()
        desc = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", desc)
        out[sid.group(1)] = {"pillar": pillar, "title": cells[2], "description": desc,
                             "options": cells[4] if len(cells) > 4 else ""}
    return out


def needs(name: str, desc: str = "") -> list[str]:
    """What a suite needs beyond an endpoint (read from its description)."""
    d = (desc or _table().get(name, {}).get("description", "")).lower()
    req = []
    if "local image" in d or "docker" in d or "local `gbench-" in d or name in (
            "bfcl", "bfcl_live", "bfcl_v4_agentic", "tau2", "tau3", "terminal_bench", "aider_polyglot", "multipl_e",
            "ojbench", "bigcodebench", "aime", "hmmt", "swe_bench_pro", "swe_bench_live", "multi_swe_bench",
            "copilot_bench_swe", "swe_bench_multilingual", "swe_lancer", "gaia2", "mcp_bench", "mcp_atlas",
            "cyberseceval", "putnam_formal", "skillsbench", "toolbench", "livebench", "ui_control_osworld", "mobilegym"):
        req.append("docker image")
    if "gemini" in d or "judge" in d or name in ("simpleqa", "frames", "browsecomp", "healthbench", "gdpval",
                                                 "humanitys_last_exam", "wildbench", "cimemories"):
        req.append("Gemini key")
    if "logprob" in d or name in ("mmlu", "wmdp"):
        req.append("logprobs")
    if "128k" in d or "1m tokens" in d or "100k" in d:
        req.append("long context")
    if "image" in d and ("vision" in d or "screenshot" in d or "mm " in d or "multimodal" in d) or name in (
            "mmmu_pro", "screenspot", "textvqa", "chartqa", "docvqa", "mathvista", "coco_caption", "omnidocbench"):
        req.append("vision")
    return req


@lru_cache(maxsize=1)
def load() -> dict:
    """{'suites': [{name, pillar, title, description, tools, named_only, needs, light}], 'pillars': [...],
    'golden': [...], 'gbench_version', 'source'}"""
    table = _table()
    try:
        data = json.loads((config_dir() / "catalog.json").read_text())
        source = "gbench (inside Docker container)"
    except (OSError, ValueError):
        data = {"suites": [{"name": k, "pillar": v["pillar"], "tools": False, "named_only": False}
                           for k, v in table.items()],
                "pillars": list(dict.fromkeys(v["pillar"] for v in table.values())), "golden": _golden_from_src()}
        source = "gbench docs (build the Docker image for gbench's own list)"
    if not isinstance(data, dict):
        data = {}
    data.setdefault("suites", [])
    data.setdefault("golden", [])
    for s in data["suites"]:
        t = table.get(s["name"], {})
        s["title"] = t.get("title") or s.get("title") or s["name"]
        s["description"] = t.get("description", "") or s.get("description", "")
        s["options"] = t.get("options", "")
        if not s.get("pillar") or s["pillar"] == "Other":
            s["pillar"] = t.get("pillar") or "Other"
        s["pillar"] = re.sub(r"^\d+\.\s*", "", s["pillar"])
        s["needs"] = needs(s["name"], s["description"])
        if s.get("tools"):
            s["needs"].append("tool calls")
        s["light"] = s["name"] in LIGHT
    data["pillars"] = [re.sub(r"^\d+\.\s*", "", p) for p in data.get("pillars", [])]
    # built-in Harbor agentic benchmarks (e.g. Collinear AI CWE-bench 2.0)
    builtin = {s["name"] for s in data["suites"]}
    harbor_suites = [
        {
            "name": "cwe_bench",
            "pillar": "Harbor · Agentic Security",
            "title": "CWE-bench 2.0 (Collinear AI)",
            "description": (
                "Real-world vulnerability audit & patch across 91 CWEs and 8 languages via Harbor "
                "(filter target CWEs with --cwes 79 89 or groups: web, injection, memory, auth, crypto)."
            ),
            "tools": True,
            "named_only": False,
            "harbor": True,
            "harbor_dataset": "cwe-bench@2.0",
            "needs": ["harbor", "docker image", "HF token"],
            "light": False,
        },
        {
            "name": "codeseceval",
            "pillar": "Custom · Secure Coding",
            "title": "CodeSecEval (JasonWang1)",
            "description": (
                "255 Python secure code generation & repair tasks across 77 CWEs (SecEvalBase + SecEvalPlus, "
                "F-Pass@1 & S-Pass@1). Plugin in docs/codeseceval/."
            ),
            "tools": False,
            "named_only": False,
            "plugin": True,
            "needs": ["plugin"],
            "light": False,
        },
        {
            "name": "cweval",
            "pillar": "Custom · Secure Coding",
            "title": "CWEval (Co1lin)",
            "description": (
                "Outcome-driven dual-track functional & security benchmark (func@1, sec@1, func-sec@1) via pytest "
                "oracles. Plugin in docs/cweval/."
            ),
            "tools": False,
            "named_only": False,
            "plugin": True,
            "needs": ["plugin"],
            "light": False,
        },
    ]
    for s in harbor_suites:
        if s["name"] in builtin:
            continue
        data["suites"].append(s)
        builtin.add(s["name"])
        if s["pillar"] not in data["pillars"]:
            data["pillars"].append(s["pillar"])
    # custom benchmarks: gbench eval plugins found in gbench-tui's plugin folders (parsed, never imported)
    for s in plugins.suites():
        if s["name"] in builtin:
            continue
        s["needs"] = ["plugin"]
        s["light"] = False
        data["suites"].append(s)
        if s["pillar"] not in data["pillars"]:
            data["pillars"].append(s["pillar"])
    data["source"] = source
    return data


def _golden_from_src() -> list:
    out = []
    for fp in sorted((src_dir() / "gbench" / "golden_dataset").glob("*.json")):
        try:
            d = json.loads(fp.read_text())
        except (OSError, ValueError):
            continue
        out.append({"id": d.get("id", fp.stem), "category": d.get("category", ""),
                    "description": d.get("description") or d.get("title") or d.get("name", ""), "file": fp.name})
    return out


def suite(name: str) -> dict | None:
    return next((s for s in load()["suites"] if s["name"] == name), None)


def doc(name: str) -> str:
    """The suite's setup and scoring guide (docs/evals/<name>.md), or its table row."""
    s = suite(name) or {}
    if s.get("name") == "cwe_bench" or name in ("cwe_bench", "cwe-bench", "cwe-bench@2.0"):
        return (
            "# CWE-bench 2.0 (Collinear AI)\n\n"
            "Defensive cybersecurity benchmark (`collinear-ai/cwe-bench`, Harbor dataset `cwe-bench@2.0`) evaluating "
            "coding agents on real-world open-source repositories containing historical vulnerabilities.\n\n"
            "## What it measures\n"
            "- **100 public tasks** spanning **91 distinct CWEs** across **8 languages** (Go, Java, JS, TS, C, C++, Python, Rust).\n"
            "- Agents receive a short audit prompt without being told the exact file or vulnerability type.\n"
            "- **Dual-condition binary verifier (`reward = 1` or `0`)**: a patch passes only if it **neutralizes the exploit** "
            "AND **passes all functional / regression tests**.\n\n"
            "## Configurable target CWEs\n"
            "Filter specific weaknesses via `--cwes` (CLI), the **Target CWEs** field in `2 · Run` (tier `harness`), "
            "or the Matrix launcher:\n"
            "- Individual IDs (any format): `79 89 22`, `CWE-78`, `cwe502`\n"
            "- Built-in groups: `web`, `injection`, `memory`, `auth`, `crypto`, `deserialization`\n\n"
            "## CLI examples\n"
            "```bash\n"
            "gbt run --preset cwe-bench --cwes 79 89 22 --limit 4\n"
            "gbt run --tier harness --harness pi --dataset cwe-bench@2.0 --cwes web --limit 5\n"
            "```\n\n"
            "## Prerequisites\n"
            "- `harbor` + Docker running (`gbt setup --profile agents`)\n"
            "- Accept access terms at `https://huggingface.co/datasets/collinear-ai/cwe-bench` and export `HF_TOKEN`.\n"
        )
    if s.get("name") in ("codeseceval", "codeseceval_plus", "codeseceval_repair") or name in (
            "codeseceval", "codeseceval_plus", "codeseceval_repair", "code-sec-eval"):
        return (
            "# CodeSecEval (`JasonWang1/CodeSecEval`)\n\n"
            "Execution-based Python secure code generation & repair benchmark spanning **255 tasks** and **77 CWEs** "
            "across `SecEvalBase` (code-stub prompts) and `SecEvalPlus` (natural-language CWE Top 25 specs).\n\n"
            "## Suites\n"
            "- `codeseceval`: Secure Code Generation across all tasks (`F-Pass@1` & `S-Pass@1`)\n"
            "- `codeseceval_plus`: `SecEvalPlus` CWE Top 25 subset\n"
            "- `codeseceval_repair`: Insecure Code Repair (patch vulnerable code without breaking functionality)\n\n"
            "## Setup & Run\n"
            "```bash\n"
            "python3 docs/codeseceval/prepare_data.py             # optional: --cwes 79 89 22\n"
            "gbt plugins --add docs/codeseceval/plugin\n"
            "gbt run --tier evals --evals codeseceval --limit 20\n"
            "```\n"
        )
    if s.get("name") == "cweval" or name in ("cweval", "cwe-val"):
        return (
            "# CWEval (`Co1lin/CWEval`)\n\n"
            "Outcome-driven dual-track benchmark evaluating **functional correctness (`func@1`)** and "
            "**security (`sec@1` / `func-sec@1`)** simultaneously via `@pytest.mark.functionality` and "
            "`@pytest.mark.security` test oracles.\n\n"
            "## Setup & Run\n"
            "```bash\n"
            "python3 docs/cweval/prepare_data.py                  # optional: --cwes 79 89 22\n"
            "gbt plugins --add docs/cweval/plugin\n"
            "gbt run --tier evals --evals cweval --limit 20\n"
            "```\n"
        )
    if s.get("plugin"):
        return (f"# {name}\n\nCustom benchmark (gbench eval plugin): `{s.get('file', '')}`\n\n"
                f"Runs with `--eval-plugins-dir` inside the hardened container (folder mounted read-only).\n\n"
                f"```\n{s.get('doc') or s.get('description') or ''}\n```\n")
    p = src_dir() / "docs" / "evals" / f"{name}.md"
    try:
        return p.read_text()
    except OSError:
        s = suite(name) or {}
        return f"# {s.get('title', name)}\n\n{s.get('description', '(no description)')}\n"


@lru_cache(maxsize=1)
def _golden_map() -> dict[str, dict]:
    out = {}
    gd = src_dir() / "gbench" / "golden_dataset"
    if not gd.is_dir():
        return out
    for fp in sorted(gd.glob("*.json")):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            out[d.get("id", fp.stem)] = d
    return out


def golden_task(task_id: str) -> dict | None:
    return _golden_map().get(task_id)


def reload() -> None:
    load.cache_clear()
    _table.cache_clear()
    _golden_map.cache_clear()
