# Defining your own benchmark for gbench-tui

gbench-tui never scores anything itself: gbench does, inside an ephemeral, hardened Docker container. A benchmark
of your own therefore takes the form gbench already supports: an **evaluation plugin**, a Python file that gbench
discovers with `--eval-plugins-dir` (gbench's `docs/evals/plugins.md`). gbench-tui finds your plugin files, mounts
their folder **read-only** into each run's container, passes `--eval-plugins-dir`, and lists the suites alongside
the built-in ones. From then on your benchmark works like any other suite:

| gbench-tui feature | what you get for a plugin suite |
|---|---|
| `8` Suites | listed under a `Custom · <PILLAR>` group, `Enter` shows the plugin's docstring, `Space` queues it |
| `2` Run / `gbt run --tier evals --evals <name>` | runs it against any endpoint (GGUF + LoRA, llama-server, vLLM, remote /v1) |
| `5` Results | score, per-category accuracy, every sample (prompt, reply, verdict, the plugin's `score_detail`) |
| `6` Leaderboard, `gbt compare`, `gbt report` | one more benchmark column, sample-by-sample diffs between runs |
| `0` Export / `gbt distill` | the samples as an eval dataset, or as a chatml / ShareGPT LoRA SFT corpus |

The worked example is [SecCodePLT secure code generation](seccodeplt/README.md): a plugin that executes the code a
model writes against functional and security unit tests (17 CWEs), and the loop from there to a LoRA that writes
safer code.

## 1. Pick the form

| your benchmark | use |
|---|---|
| prompts with a checkable answer (exact / contains / numeric / multiple choice) | a few lines of plugin that read your JSONL and use a simple `eval_fn` (template below), or gbench's no-code `--eval-custom-jsonl` outside gbench-tui |
| custom loading, executing code, a metric of your own, an LLM judge | a full plugin (this guide) |

## 2. Write the plugin

A plugin is a `.py` file. gbench registers every module-level function named `run_<name>` (suite `<name>`,
lower-case) and every callable in a module-level `SUITES = {"name": fn}` dict. **Every** `run_*` function becomes a
suite, so give helpers other names (`execute_tests`, not `run_tests`). `PILLAR = "..."` sets the group heading.

```python
"""My benchmark: one line that gbench-tui shows in the Suites screen.

The rest of this docstring is the suite's guide (Suites → Enter).
"""
import json
from pathlib import Path

PILLAR = "MY DOMAIN"


class DatasetUnavailableError(RuntimeError):      # gbench reports it as INFRA REQUIRED, never as a 0% score
    pass


def _samples():
    p = Path(__file__).with_name("my_benchmark.jsonl")   # data next to the plugin: the folder is mounted read-only
    if not p.is_file():
        raise DatasetUnavailableError(f"{p} not found")
    for line in p.read_text().splitlines():
        row = json.loads(line)
        # (messages, gold, extra): extra["category"] groups results, extra["id"] names the sample
        yield ([{"role": "user", "content": row["prompt"]}], row["answer"],
               {"category": row.get("category", "all"), "id": row["id"]})


def _score(response: str, gold) -> bool:          # thinking tags are already stripped from `response`
    return gold.strip().lower() in response.lower()


def run_my_benchmark(model_name, base_url, concurrency, enable_thinking=False, **kwargs):
    """My benchmark: what one sample measures (shown in Suites and `gbt plugins`)."""
    from gbench.runners.eval_suites.base import run_eval_suite   # gbench exists only inside the container
    return run_eval_suite(
        eval_name="my_benchmark", model_name=model_name, base_url=base_url, concurrency=concurrency,
        samples=list(_samples()), eval_fn=_score, thinking=enable_thinking,
        limit=kwargs.get("limit"), max_output_tokens=kwargs.get("max_output_tokens"),
        temperature=kwargs.get("temperature"), attempt_count=kwargs.get("attempt_count"),
        extra_payload=kwargs.get("extra_payload"),
    )
```

What `run_eval_suite` does for you: sends the requests (`--eval-concurrency`), applies the run's temperature, token
budget, thinking mode and attempt count, takes the stratified `--eval-limit` subset (by `category`), scores each reply
with `eval_fn(response, gold)`, keeps a harness error (no reply, server parser lost the text) out of the score
instead of counting it wrong, and writes `sample_traces` (prompt, reply, reasoning, verdict) that gbench-tui shows
and exports.

Rules worth knowing (from gbench's plugin contract):

- Accept `**kwargs`; gbench adds settings over time.
- Never return a guessed or zeroed score. If a prerequisite is missing, raise (`DatasetUnavailableError`, or
  `gbench.runners.eval_suites.swebench_common.infra_required(...)` for a missing tool or image). The run shows
  `INFRA REQUIRED` with your message.
- Keep `extra` to `category` and an id key (`id`, `task_id`, …). Any other key is sent in the request body.
- You can add fields to the returned dict and to each trace after `run_eval_suite` returns (the SecCodePLT plugin
  adds a per-label breakdown and a per-sample `score_detail`, which gbench-tui shows in Results).

**Data.** The container gets no HF token and only reaches the endpoint plus Hugging Face / GitHub hosts. Ship data
the plugin can read next to it (prepared on the host if it is gated), or download a public dataset inside the
plugin (the HF cache in the container is `/work/hf`, kept between runs).

**Executing model output.** The plugin runs inside the container (read-only rootfs, all capabilities dropped,
non-root, RAM/CPU/PID caps, removed after the run). If you run generated code, run it in a child process with a
timeout and rlimits as `seccodeplt.py` does (`execute_tests`). Also disable sockets in that child: the container has
network access to reach the endpoint.

## 3. Register it with gbench-tui

Any of these works. Each folder is mounted at `/plugins/<i>` in the container:

```bash
mkdir -p ~/.config/gbench-tui/plugins && cp my_benchmark.py my_benchmark.jsonl ~/.config/gbench-tui/plugins/
gbt plugins --add path/to/folder          # saved in config.json (`plugin_dirs`); --remove to undo
GBTUI_PLUGINS=/a:/b gbt                    # one-off, for this process
```

`gbt plugins` lists the folders and the suites they define. On the host the files are only *parsed* (Python `ast`),
never imported or executed. Discovery follows gbench's rules: recursive `*.py`, skipping files that start with
`_`, `.` or `test_`, plus `dataset_utils.py`. Check what gbench itself sees, inside the image:

```bash
docker run --rm --network none -v "$PWD/my_plugins:/plugins/0:ro" gbtui-gbench:v3 \
    gbench --list plugins --eval-plugins-dir /plugins/0
```

## 4. Test it before trusting a number

1. **Unit-test the scorer offline.** Score answers you know are right and answers you know are wrong, inside the
   image so the Python version and libraries match:
   `docker run --rm --network none -v "$PWD/plugin:/plugins/0:ro" gbtui-gbench:v3 /opt/gbench/bin/python /plugins/0/my_benchmark.py --selftest`
   (the SecCodePLT plugin's self-test runs all 819 reference solutions: patched code scores 100% secure,
   vulnerable code 100% insecure).
2. **Smoke run** a handful of samples: `gbt run --tier evals --evals my_benchmark --limit 5`.
3. **Read the samples** in Results (`5` → run → `Enter`): is the prompt what you meant, is the reply parsed the way
   you expect, does each verdict look right?
4. **Full run**: `--limit 0` runs every sample.

## 5. Use the results

- Compare endpoints and LoRAs: Leaderboard (`6`), `gbt compare RUN_A RUN_B` (regressions and improvements by sample).
- Make a training set from a strong model's passing replies (rejection sampling):
  `gbt distill OUT --runs <teacher run> --filter passed` writes `OUT/data/train.jsonl` in the chatml schema, one
  `{"messages": [...], "metadata": {...}}` per sample, with a README for TRL / Unsloth (fields and conventions:
  [export-format.md](export-format.md)). Keep a held-out split: the
  SecCodePLT plugin has separate `_train` and test suites, so the LoRA is never evaluated on tasks it trained on.
  `--runs` exports **every** suite of the selected runs, so if the teacher run also holds your test suites, train
  only on the rows whose `metadata.suite` is the training suite (`train_lora.py --suites`, the default there).

## Files

| path | what |
|---|---|
| `src/gbtui/plugins.py` | discovery (ast), mounts, `--eval-plugins-dir` |
| [`seccodeplt/plugin/seccodeplt.py`](seccodeplt/plugin/seccodeplt.py) | the example plugin (3 suites) |
| [`seccodeplt/prepare_data.py`](seccodeplt/prepare_data.py) | builds its data file from the gated HF dataset |
| [`seccodeplt/train_lora.py`](seccodeplt/train_lora.py) | LoRA SFT on a `gbt distill` export, then a GGUF adapter |
