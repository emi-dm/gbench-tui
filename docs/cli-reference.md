# CLI Reference

All subcommands work identically under **`gbt`**, **`gbtui`**, or **`gbench-tui`**. Running `gbt` with no subcommand opens the TUI.

---

## Setup & Environment

```bash
gbt --version
gbt setup --profile llm|agents|full [--harnesses pi opencode hermes aider claude-code]
gbt setup --check                     # audit Docker, gbench image, Harbor, harnesses & llama.cpp
gbt catalog                           # refresh gbench's suite catalog in an offline container
gbt prune                             # remove Docker containers left by dead processes
```

---

## Endpoints, GGUFs & LoRAs

```bash
gbt endpoints                         # list endpoints (URL, quant, adapter, ctx) and probe health
gbt discover [--add]                  # auto-discover Ollama, LM Studio, llama-server, vLLM on localhost
gbt import-gguf DIR [--recursive] [--add]
                                      # scan .gguf headers (v2/v3) and optionally import base models
gbt loras [--author ORG] [--base MODEL] [--harness HARNESS]
          [--download REPO_OR_FILE] [--attach BASE_ENDPOINT]
                                      # browse, download & attach harness-hub GGUF LoRAs
gbt serve [ENDPOINT] [--stop]         # start or stop llama-server for a GGUF (+ optional LoRA)
```

---

## Benchmarks, Sweeps & Harbor Matrices

```bash
gbt run [--endpoint NAME] [--preset smoke|core|coding|quant-shootout|harness-smoke]
        [--tier golden|evals|perf|preflight|harness]
        [--evals SUITE ...] [--golden-tasks TASK ...]
        [--harness pi|opencode|hermes|claude-code|openhands|aider]
        [--tool-mode normal|code_mode] [--dataset DATASET] [--tasks PATTERN ...]
        [--limit N] [--max-output-tokens N] [--concurrency N]
        [--temperature T] [--thinking | --no-thinking]
        [--perf-mode personal|quick] [--ctx N] [--memory GB] [--stop-server]

gbt sweep (--endpoints E1 E2 ... | --folder DIR) [--preset quant-shootout] [--stop-server]

gbt matrix --endpoints E1 E2 ... [--harnesses pi opencode ...]
           [--tool-mode normal|code_mode|both] [--dataset terminal-bench@2.0]
           [--tasks PATTERN ...] [--limit N] [--max-output-tokens N]
           [--concurrency N] [--stop-server]
```

---

## Harness Lens & Interactive Play

```bash
gbt lens                              # list all 6 profiled harnesses
gbt lens HARNESS [--prompt]           # inspect a harness or print its full system prompt
gbt lens --compare A B                # side-by-side comparison of two harnesses
gbt play [ENDPOINT] --harness hermes|pi|opencode|claude-code|openhands|aider [--ctx N]
```

---

## Results, Diagnostics, Leaderboards & Reports

```bash
gbt results                           # list runs with quant, adapter, harness, tool_mode & notes
gbt compare RUN_A RUN_B               # sample-by-sample regressions, improvements & token economy
gbt metrics [BENCHMARK]               # print all metric formulas or one suite's scoring protocol
gbt leaderboard [--comparable]        # regenerate leaderboard.md, leaderboard.html & leaderboard.json
gbt report [--out DIR] [--comparable] # generate comparative report.md & report.html
```

---

## Distillation, Export & Custom Plugins

```bash
gbt distill OUT_DIR [--schema chatml|sharegpt] [--filter passed|all|failed]
                    [--reasoning think_tags|reasoning_content|strip]
                    [--format jsonl|parquet|both] [--runs ID ...]

gbt export OUT_DIR [--schema gbench|chatml|sharegpt] [--filter all|passed|failed]
                   [--reasoning think_tags|reasoning_content|strip]
                   [--format jsonl|parquet|both] [--failures] [--runs ID ...]

gbt plugins [--add DIR] [--remove DIR]
```

See [Export & Distillation Format](export-format.md) and [Custom Benchmarks](custom-benchmarks.md) for details.
