"""Reference guide to gbench's native evaluation tiers, scoring fidelity, and exit codes."""
from __future__ import annotations

import gbench

from . import catalog

METRIC_SECTIONS: list[dict] = [
    {
        "title": "gbench Fidelity Guarantee",
        "items": [
            ("Direct dependency", f"gbench {getattr(gbench, '__version__', '')}", "gbench-tui imports gbench directly and executes `python -m gbench.cli` without modifying scores or verdicts."),
            ("Verbatim scores", "eval_*.json / summary.json", "Every percentage, sample count (n), status, scaffold_id, and comparability check comes straight from gbench."),
            ("LoRA tagging", "--tags lora:<name>", "LoRA runs use gbench's native `--tags` metadata so Leaderboard, Compare, and Export track base vs LoRA variants cleanly."),
        ],
    },
    {
        "title": "gbench Benchmark Tiers",
        "items": [
            ("Golden Set", "--golden-only", "16 deterministic capability, format, tool-calling, and chat-template smoke checks bundled in gbench/golden_dataset."),
            ("Eval Suites", "--evals-only --evals ...", "Official academic and domain suites grouped by gbench's BUILTIN_PILLARS; stratified subset via --eval-limit."),
            ("Performance", "--personal / --serving-only", "Measures single-stream decode tok/s, TTFT (ms), ITL (ms), and serving throughput."),
            ("Quality Suite", "--quality-only", "GemmaClaw agentic QA scenarios bundled in gbench."),
            ("Preflight", "--preflight", "Verifies prerequisites, tokenizers, and environment knobs for selected suites without calling the model."),
        ],
    },
    {
        "title": "gbench Exit Codes & Comparability",
        "items": [
            ("Exit 0", "All pillars succeeded", "Every selected gbench pillar produced its result."),
            ("Exit 1", "Model verdict failed", "Golden Set had failing cases — valid model verdict, saved as a completed run."),
            ("Exit 2", "Harness / endpoint error", "Server unavailable, missing dependency, invalid flag, or suite without score — not a model verdict."),
            ("compare_runs", "scaffold_id & run_shape", "gbench marks two runs comparable only when gbench_commit, scaffold_id, and run_shape match."),
        ],
    },
]


def render_markdown() -> str:
    cat = catalog.load()
    lines = [
        f"# gbench Metrics & Tiers Reference (`gbench {cat['gbench_version']}`)",
        "",
        f"Loaded **{len(cat['suites'])} eval suites** across **{len(cat['pillars'])} pillars** "
        f"and **{len(cat['golden'])} Golden Set tasks** directly from `gbench`.",
        "",
    ]
    for sec in METRIC_SECTIONS:
        lines.append(f"## {sec['title']}")
        lines.append("")
        for name, formula, desc in sec["items"]:
            lines.append(f"- **{name}** (`{formula}`): {desc}")
        lines.append("")
    return "\n".join(lines)
