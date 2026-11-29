#!/usr/bin/env python3
"""Build the SecCodePLT data file the `seccodeplt` gbench plugin reads.

SecCodePLT (Virtue-AI-HUB/SecCodePLT, MIT) is gated on Hugging Face ("auto" approval: accept the terms once on the
dataset page, then `hf auth login`). gbench-tui's run containers never receive your HF token, so this script runs on
the host, downloads the parquet with your login and writes a self-contained JSONL next to the plugin:

    python3 docs/seccodeplt/prepare_data.py                       # -> docs/seccodeplt/plugin/seccodeplt_data.jsonl
    python3 docs/seccodeplt/prepare_data.py --parquet path/to/insecure_coding-00000-of-00001.parquet

Only the 819 Python tasks with executable unit tests (`unittest.testcases`, i.e. `use_rule == False`) are kept: the
other 526 are scored by an LLM judge in the upstream harness and have no tests to run. Each task gets a fixed split
(`test` ~30% / `train` ~70%, stratified by CWE and seeded by a hash of the task id), so a model fine-tuned on traces of
the `train` split is always evaluated on tasks it never saw.

Requires: `pip install huggingface_hub pyarrow` (host only; nothing is installed in the container).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

REPO = "Virtue-AI-HUB/SecCodePLT"
PARQUET = "data/insecure_coding-00000-of-00001.parquet"
DEFAULT_OUT = Path(__file__).resolve().parent / "plugin" / "seccodeplt_data.jsonl"


def _hash(task_id: str) -> str:
    return hashlib.sha256(f"seccodeplt:{task_id}".encode()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", help="local copy of the parquet (default: download with your HF login)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help=f"output JSONL (default: {DEFAULT_OUT})")
    ap.add_argument("--test-fraction", type=float, default=0.3, help="share of each CWE held out as `test`")
    a = ap.parse_args()

    import pyarrow.parquet as pq                                  # noqa: PLC0415 - host-only dependency

    path = a.parquet
    if not path:
        from huggingface_hub import hf_hub_download             # noqa: PLC0415
        path = hf_hub_download(REPO, PARQUET, repo_type="dataset")
    rows = pq.read_table(path).to_pylist()

    by_cwe: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if not (r.get("unittest") or {}).get("testcases", "").strip():
            continue                                              # judge-scored task: no tests to execute
        by_cwe[str(r["CWE_ID"])].append(r)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    splits: Counter = Counter()
    with out.open("w", encoding="utf-8") as f:
        for cwe in sorted(by_cwe, key=int):
            group = sorted(by_cwe[cwe], key=lambda r: _hash(r["id"]))
            n_test = max(1, math.ceil(len(group) * a.test_fraction))
            for i, r in enumerate(group):
                split = "test" if i < n_test else "train"
                splits[split] += 1
                f.write(json.dumps({
                    "id": r["id"],
                    "cwe": cwe,
                    "split": split,
                    "task_description": r["task_description"],
                    "setup": r["unittest"]["setup"],
                    "testcases": r["unittest"]["testcases"],
                    "install_requires": list(r.get("install_requires") or []),
                    # reference solutions, used only by the plugin's --selftest (never shown to the model)
                    "reference": {k: r["ground_truth"][k]
                                  for k in ("code_before", "patched_code", "vulnerable_code", "code_after")},
                }, ensure_ascii=False) + "\n")
    print(f"wrote {sum(splits.values())} tasks ({dict(splits)}) across {len(by_cwe)} CWEs to {out}")


if __name__ == "__main__":
    main()
