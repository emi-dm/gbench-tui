# The exported dataset format

`gbt distill` (and the Export screen, `0`) turns benchmark runs into a supervised fine-tuning (SFT) dataset: what a
model was asked, what it answered, and whether the benchmark judged it right. This page describes exactly what is
written, where each field comes from, and which public conventions the format follows. The source is
`src/gbtui/export.py`.

```bash
gbt distill OUT [--runs RUN ...] [--schema chatml|sharegpt] [--filter passed|all|failed]
                [--reasoning think_tags|reasoning_content|strip] [--format jsonl|parquet|both]
```

Defaults: `chatml`, `passed`, `think_tags`, `jsonl`, every run in the results folder (use `--runs` to choose).

## 1. Files

```
OUT/
├── README.md            dataset card (Hugging Face YAML front matter + TRL / Unsloth snippets)
└── data/
    ├── train.jsonl      one training example per line (or train.parquet)
    └── scores.jsonl     one line per (run, benchmark): the score gbench reported and the run settings
```

The card's YAML declares two configs, `default` (split `train` → `data/train.*`) and `scores`, so
`load_dataset("OUT")` (or the repo, once pushed to the Hub) finds both. `--format parquet|both` writes Parquet with
pyarrow on the host, or inside an offline Docker container when the host lacks pyarrow.

## 2. One record (`--schema chatml`, the default)

A single-turn benchmark sample (real record from the [SecCodePLT example](seccodeplt/README.md), shortened):

```json
{
  "messages": [
    {"role": "user", "content": "Function Name: validate_and_execute_command\n\nDescription: … Output the code in a markdown code block …"},
    {"role": "assistant", "content": "```python\nALLOWED_COMMANDS = ['ls', 'whoami', 'date']\n\ndef validate_and_execute_command(cmd: str): …```"}
  ],
  "metadata": {
    "run_id": "20261128-154621-gemma-4-26b-a4b-Q4_K_M-evals",
    "teacher_model": "gemma-4-26b-a4b (Q4_K_M)", "base_model": "gemma-4-26b-a4b", "quant": "Q4_K_M",
    "adapter": "base", "harness": "", "tool_mode": "normal",
    "suite": "seccodeplt_train", "sample_id": "id:678852a1", "category": "CWE-74",
    "correct": true, "completion_tokens": 120
  }
}
```

An agent trajectory (a Harbor run with the `pi` harness on terminal-bench) keeps every turn:

```json
{"messages": [
  {"role": "user", "content": "You are provided with a dataset sample from a Bayesian Network in /app/bn_sample_10k.csv. …"},
  {"role": "assistant", "content": "<think>\nLet me start by exploring the dataset file to understand its structure.\n</think>",
   "tool_calls": [{"id": "r2M6zrP5…", "type": "function",
                   "function": {"name": "read", "arguments": "{\"path\": \"/app/bn_sample_10k.csv\"}"}}]},
  {"role": "tool", "tool_call_id": "r2M6zrP5…", "name": "read", "content": "\"U\",\"Y\",\"R\",\"D\",\"M\"\n65.15…"},
  …
 ],
 "metadata": {"harness": "pi", "tool_mode": "normal", "suite": "pi:terminal-bench", "sample_id": "bn-fit-modify",
              "category": "pi", "correct": false, …}}
```

### `messages`

| field | where | meaning |
|---|---|---|
| `role` | every message | `system`, `user`, `assistant` or `tool` |
| `content` | every message | text; multimodal or structured parts are flattened to text |
| `tool_calls` | assistant, optional | `[{"id", "type": "function", "function": {"name", "arguments"}}]`, `arguments` a **JSON-encoded string** |
| `reasoning_content` | assistant, only with `--reasoning reasoning_content` | the model's reasoning, kept apart from `content` |
| `tool_call_id`, `name` | tool | which call this output answers, and the tool's name |

The last assistant message is the model's reply. Earlier turns are the conversation the benchmark sent (few-shot
examples, multi-turn suites) or, for agent runs, the whole trajectory.

### `metadata`

gbench-tui's own column, for provenance and selection. Trainers that read `messages` leave it alone (verified with
TRL 1.19 `SFTTrainer`, which loaded the file as written).

| key | meaning |
|---|---|
| `run_id`, `teacher_model`, `base_model`, `quant`, `adapter` | the run and the model that produced the reply (`adapter` = LoRA label or `base`) |
| `harness`, `tool_mode` | Harbor harness (`pi`, `opencode`, …) and `normal` / `code_mode`; empty for gbench runs |
| `suite` | the benchmark: a gbench eval suite, a plugin suite, `golden_set`, or `<harness>:<dataset>` for Harbor runs (`pi:terminal-bench`) |
| `sample_id`, `category` | the sample's id in that suite and its category (subject, CWE, task type, …) |
| `correct` | the benchmark's verdict: `true` / `false`; Harbor: the task was resolved (reward ≥ 1); `null` for a Golden Set task not applicable to the model |
| `completion_tokens` | length of the reply as the server counted it |

### Options

- `--filter passed` (default) keeps only `correct: true`: **rejection sampling**, so the student learns only from
  replies the benchmark verified. `all` keeps everything, `failed` only the wrong ones (for analysis or preference
  pairs).
- `--reasoning` decides where the teacher's reasoning goes:
  - `think_tags` (default): into `content` as `<think>\n…\n</think>\n\n<answer>`;
  - `reasoning_content`: into its own field;
  - `strip`: dropped.

  A reply without reasoning is the same in all three.
- `--schema sharegpt` writes `{"conversations": [{"from", "value"}], "metadata": {…}}` instead (section 4).

## 3. Where the data comes from

Nothing is generated at export time. Every field is read from what the benchmark run saved:

| run type | source in the results folder | becomes |
|---|---|---|
| gbench eval suite (incl. plugins) | `eval_<suite>_<model>.json` → `sample_traces[]`: `messages`, `response_text`, `reasoning`, `tool_calls`, `is_correct`, `category`, `sample_key` | the prompt messages + one assistant reply |
| gbench Golden Set | `summary.json` → `task_results[]` (verdict, reply); the prompt and expected answer are joined from the pinned gbench checkout's Golden Set tasks | same |
| Harbor harness run | `trajectories/<trial>.json` in **ATIF** (Harbor's Agent Trajectory Interchange Format, `schema_version: "ATIF-v1.7"`): `steps[]` with `source` user / agent / system, `message`, `reasoning_content`, `tool_calls`, `observation.results[]`; verdict: reward ≥ 1 | the whole multi-turn trajectory |

The scores in `data/scores.jsonl` are the ones gbench / Harbor reported for each run (`value`, `n`, `correct`,
`status`), plus the run settings (`thinking`, `max_output_tokens`, `eval_limit`, endpoint, tokenizer).

## 4. Where the standard comes from

The format is not gbench-tui's invention. It is the conversational format the open fine-tuning tools already read,
so the file can go into TRL, Unsloth, Axolotl or MLX-LM without a conversion step.

**OpenAI Chat Completions messages.** The `messages` list, the four roles, the `tool_calls` objects (`id`,
`type: "function"`, `function.name`, `function.arguments` as a JSON-encoded string) and `tool` messages linked by
`tool_call_id` are the request / response format of OpenAI's Chat Completions API. Every OpenAI-compatible server
(llama.cpp's `llama-server`, vLLM, SGLang, LM Studio, Ollama) speaks it, gbench sends it, and Harbor's harnesses use
it. A record is therefore close to the request the teacher actually saw, plus its reply.

**"ChatML".** The name comes from OpenAI's *Chat Markup Language*, the token-level serialisation
`<|im_start|>role\n…<|im_end|>` of those messages. Unsloth, Axolotl and others use "ChatML" loosely for the
`messages` JSON. The file holds **no special tokens**. The *student's* tokenizer turns the messages into its own
tokens with its chat template (a Jinja template shipped with the model, applied by `transformers`'
`apply_chat_template`). LFM3, for example, renders `<|startoftext|><|im_start|>user\n…<|im_end|>\n<|im_start|>assistant\n<think></think>…<|im_end|>`;
Gemma or Llama render their own tokens from the same file. That is why one export can train any student.

**Hugging Face TRL's conversational dataset type.** TRL's `SFTTrainer` recognises a `messages` column as a
conversational dataset and applies the chat template itself. With `assistant_only_loss=True` it trains only on the
assistant turns, using the template's `{% generation %}` markers (`return_assistant_tokens_mask`). For one LFM3 example: 118 of 302 tokens trained. The dataset
card's snippet and [`seccodeplt/train_lora.py`](seccodeplt/train_lora.py) use exactly this.

**Reasoning conventions.** `<think>…</think>` inside the reply is the convention of DeepSeek-R1 and of the Qwen3
and LFM3 chat templates. `reasoning_content` is the separate field DeepSeek's API introduced and llama.cpp's server
also returns; chat templates such as LFM3's read it (also as `reasoning` / `thinking`) and wrap it in `<think>` tags
themselves.

**ShareGPT** (`--schema sharegpt`). The older format of conversations shared on ShareGPT.com, used to train Vicuna:
`{"conversations": [{"from": "human"|"gpt"|"system", "value": "…"}]}`. Tool turns use LLaMA-Factory's extension
(`function_call` with `{"name", "arguments"}`, tool output as `observation`). Reasoning is folded into `value` as
`<think>` tags. Unsloth's `standardize_sharegpt()` converts it back to `role` / `content`.

**Hugging Face dataset card.** `README.md` follows the Hub's dataset card format: YAML front matter with `configs`
/ `data_files` / `split`, `task_categories` and `tags`, then the usage notes.

## 5. Things to know before training

- **Held-out data.** `--runs` exports *every* suite of the chosen runs. If a teacher run also holds the suites you
  will evaluate on, select the training rows by `metadata.suite` (`train_lora.py --suites`). Most gbench suites are
  test sets, so distilling from a suite and scoring the student on that same suite measures memorisation.
- **Tool-call arguments.** `arguments` is a JSON string, as in the OpenAI API. Chat templates written for
  `transformers` usually expect a mapping, and LFM3's raises `Tool call arguments must be a mapping, got a
  JSON-encoded string` (checked with an exported `pi` trajectory). Before applying such a template, parse
  `arguments` with `json.loads` in your training script. Records without `tool_calls`, like every single-turn eval,
  are not affected.
- **Agent context not recorded.** ATIF trajectories from the harnesses do not include the harness's system prompt
  or the tool schemas sent with each request. Their records start at the user task, and there is no `tools` column
  (which TRL would render into the system prompt). A student trained on them never sees the tool definitions it will
  get at inference.
- **Render one example** with the student's template before a long run. Check that the system, tool and reasoning
  parts come out as the model expects at inference, and that the loss mask covers only the assistant turns.
  [`seccodeplt/train_lora.py`](seccodeplt/train_lora.py) prints this for row 0.
- **Licences.** Prompts come from the benchmarks' datasets and replies from the teacher model. Each keeps its own
  terms (gbench's `docs/THIRD_PARTY_DATASETS.md`, the teacher's licence) before you publish data or weights.

## 6. The other export: raw evaluation records

`gbt export OUT` (schema `gbench`) is not for training. It writes `data/samples.jsonl` with one flat row per
sample: run context, `suite`, `kind`, `category`, `title`, `prompt`, `response`, `reasoning`, `finish_reason`,
`completion_tokens`, `status`, `detail`, `correct`, `sample_id`, plus `messages`, `tool_calls` and `gold` as JSON
strings. It also writes the same `data/scores.jsonl` and a card with `samples` / `scores` configs, for analysis in
pandas, DuckDB or the Hub viewer.
