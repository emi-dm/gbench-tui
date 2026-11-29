#!/usr/bin/env python3
"""LoRA SFT on a dataset exported by `gbt distill` (chatml schema), then a GGUF adapter for llama-server / gbench-tui.

This is the recipe of the dataset card `gbt distill` writes (Hugging Face TRL `SFTTrainer` on the `messages` column,
`assistant_only_loss=True`), with plain PEFT instead of Unsloth so it also runs on Apple Silicon (MPS) and CPU. The
exported `data/train.jsonl` is loaded exactly as written, `metadata` column included: nothing is converted. Rows are
only selected by `metadata.suite` (`--suites`, default `seccodeplt_train`), because `gbt distill --runs` exports every
suite of a run and a teacher run often also holds the test suites.

    python3 docs/seccodeplt/train_lora.py --data ~/datasets/seccodeplt-gemma/data/train.jsonl \\
        --base LiquidAI/LFM3-1.7B --out ~/loras/lfm3-seccodeplt \\
        --gguf-converter ~/src/llama.cpp/convert_lora_to_gguf.py

Writes `<out>/adapter/` (PEFT safetensors) and, with --gguf-converter, `<out>/<name>-F16.gguf`, which an endpoint
uses as its `lora` (Endpoints screen `l`, or `"lora": "<path>"` in config.json) to be evaluated like any model.

Requires: torch, transformers, trl>=0.20, peft, datasets, accelerate (+ llama.cpp's gguf-py for the conversion).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", required=True, help="data/train.jsonl from `gbt distill` (chatml schema)")
    ap.add_argument("--base", default="LiquidAI/LFM3-1.7B", help="HF id or path of the student base model")
    ap.add_argument("--out", required=True, help="output folder")
    ap.add_argument("--name", default="", help="adapter name (default: the out folder's name)")
    ap.add_argument("--epochs", type=float, default=2)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--grad-accum", type=int, default=2)
    ap.add_argument("--max-length", type=int, default=4096)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--suites", nargs="+", default=["seccodeplt_train"],
                    help="keep only rows whose metadata.suite is one of these (default: seccodeplt_train, so the "
                         "test suites a teacher run may also contain never leak into training); 'all' keeps every row")
    ap.add_argument("--gguf-converter", help="path to llama.cpp's convert_lora_to_gguf.py (optional)")
    a = ap.parse_args()

    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    name = a.name or out.name
    device = "mps" if torch.backends.mps.is_available() else ("cuda" if torch.cuda.is_available() else "cpu")
    dtype = torch.bfloat16 if device in ("mps", "cuda") else torch.float32

    dataset = load_dataset("json", data_files=str(Path(a.data).expanduser()), split="train")
    if "all" not in a.suites:
        n = len(dataset)
        dataset = dataset.filter(lambda r: (r.get("metadata") or {}).get("suite") in a.suites)
        print(f"kept {len(dataset)}/{n} rows from suites {a.suites}")
    if not len(dataset):
        raise SystemExit("no training rows (check --data and --suites)")
    print(f"dataset: {len(dataset)} rows, columns {dataset.column_names}")

    tokenizer = AutoTokenizer.from_pretrained(a.base, trust_remote_code=True)
    model = AutoModelForCausalLM.from_pretrained(a.base, dtype=dtype, trust_remote_code=True).to(device)

    peft_config = LoraConfig(r=a.rank, lora_alpha=a.alpha, lora_dropout=0.0, target_modules="all-linear",
                             task_type="CAUSAL_LM")
    args = SFTConfig(
        output_dir=str(out / "checkpoints"),
        max_length=a.max_length,
        per_device_train_batch_size=a.batch,
        gradient_accumulation_steps=a.grad_accum,
        learning_rate=a.lr,
        lr_scheduler_type="cosine",
        warmup_steps=0.05,                        # a float < 1 is a ratio of the total steps (transformers 5)
        num_train_epochs=a.epochs,
        assistant_only_loss=True,                 # loss on the assistant turns only (chat template's generation marks)
        logging_steps=5,
        save_strategy="no",
        report_to=[],
        seed=a.seed,
        bf16=False, fp16=False,                   # weights already in bf16 on MPS/CUDA; LoRA params stay fp32
        dataloader_pin_memory=False,
    )
    trainer = SFTTrainer(model=model, args=args, train_dataset=dataset, processing_class=tokenizer,
                         peft_config=peft_config)
    # show what the model is trained on: one rendered example with its loss mask
    ex = trainer.train_dataset[0]
    ids = ex["input_ids"]
    mask = ex.get("assistant_masks") or [int(t != -100) for t in ex.get("labels", [])]   # TRL >= 1.x: in labels
    if mask:
        trained = [t for t, m in zip(ids, mask) if m]
        print(f"example 0: {len(ids)} tokens, {len(trained)} trained (assistant) tokens")
        print("  trained text:", repr(tokenizer.decode(trained)[:200]), "...", repr(tokenizer.decode(trained)[-40:]))
    stats = trainer.train()
    adapter = out / "adapter"
    trainer.model.save_pretrained(str(adapter))
    tokenizer.save_pretrained(str(adapter))
    (out / "train_stats.json").write_text(json.dumps({"rows": len(dataset), **stats.metrics,
                                                      "log": trainer.state.log_history}, indent=2))
    print(f"✔ adapter: {adapter}")

    if a.gguf_converter:
        gguf = out / f"{name}-F16.gguf"
        cmd = [sys.executable, str(Path(a.gguf_converter).expanduser()), str(adapter), "--outtype", "f16",
               "--outfile", str(gguf)]
        if Path(a.base).expanduser().is_dir():
            cmd += ["--base", str(Path(a.base).expanduser())]
        else:
            cmd += ["--base-model-id", a.base]
        print("$ " + " ".join(cmd))
        subprocess.run(cmd, check=True)
        print(f"✔ GGUF LoRA: {gguf}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
