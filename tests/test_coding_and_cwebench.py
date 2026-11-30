"""Tests for Collinear AI CWE-bench (configurable target CWEs) and Coding Score (LLM vs Agentic · Security vs Dimensions)."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gbtui import coding, config, harbor_runner, leaderboard, results as R, runner


class TestCweBenchIntegration(unittest.TestCase):
    def test_cwe_normalization_groups_and_patterns(self):
        self.assertEqual(harbor_runner.normalize_cwe("79"), "CWE-79")
        self.assertEqual(harbor_runner.normalize_cwe("cwe089"), "CWE-89")
        self.assertEqual(harbor_runner.normalize_cwe("CWE_22"), "CWE-22")
        self.assertEqual(harbor_runner.normalize_cwe("not-a-cwe"), "")

        expanded = harbor_runner.expand_cwe_targets("79, CWE-89; cwe22 79")
        self.assertEqual(expanded, ["CWE-79", "CWE-89", "CWE-22"])

        grp = harbor_runner.expand_cwe_targets(["web", "78"])
        self.assertIn("CWE-79", grp)
        self.assertIn("CWE-89", grp)
        self.assertIn("CWE-78", grp)
        self.assertEqual(len(grp), len(set(grp)))

        pats = harbor_runner.cwe_task_patterns(["79", "CWE-89"])
        self.assertEqual(pats, ["*-cwe79-*", "*-cwe89-*"])

        self.assertEqual(harbor_runner.extract_cwe_from_task("go-cwe79-xss-01"), "CWE-79")
        self.assertEqual(harbor_runner.extract_cwe_from_task("python-cwe-089-sqli"), "CWE-89")
        self.assertEqual(harbor_runner.extract_cwe_from_task("terminal-task-01"), "")

    def test_cwe_bench_build_args_and_env(self):
        ep = config.Endpoint(name="lfm3", base_url="http://127.0.0.1:8080/v1", model="lfm3-1.7b")
        args = harbor_runner.build_args(
            ep, "pi", "collinear-ai/cwe-bench", Path("/tmp/jobs"), "job-1",
            limit=4, cwes=["79", "CWE-89"],
        )
        self.assertIn("--repo", args)
        self.assertEqual(args[args.index("--repo") + 1], harbor_runner.CWE_BENCH_REPO)
        self.assertEqual(args[args.index("--dataset") + 1], "cwe-bench@2.0")
        self.assertIn("*-cwe79-*", args)
        self.assertIn("*-cwe89-*", args)
        self.assertIn("--n-tasks", args)

        with mock.patch.dict(os.environ, {"HF_TOKEN": "hf_test_secret_123"}):
            env_cwe = harbor_runner.build_env(ep, dataset="cwe-bench@2.0")
            self.assertEqual(env_cwe.get("HF_TOKEN"), "hf_test_secret_123")
            env_tb = harbor_runner.build_env(ep, dataset="terminal-bench@2.0")
            self.assertNotIn("HF_TOKEN", env_tb)

    def test_cwe_bench_parse_job_breakdown(self):
        jdir = Path(tempfile.mkdtemp())
        for tname, rew in [
            ("go-cwe79-01", 1.0),
            ("python-cwe79-02", 0.0),
            ("java-cwe89-01", 1.0),
        ]:
            td = jdir / f"{tname}__trial"
            (td / "agent").mkdir(parents=True)
            (td / "result.json").write_text(json.dumps({
                "task_name": tname,
                "trial_name": f"{tname}__trial",
                "verifier_result": {"rewards": {"reward": rew}},
            }))
        summary, trials = harbor_runner.parse_job(
            jdir, "pi", "cwe-bench@2.0", target_cwes=["79", "89"],
        )
        ent = summary["models"][0]
        self.assertEqual(ent["dataset_short"], "cwe-bench")
        self.assertEqual(ent["target_cwes"], ["CWE-79", "CWE-89"])
        self.assertEqual(ent["cwe_breakdown"]["CWE-79"], {"resolved": 1, "total": 2, "rate": 50.0})
        self.assertEqual(ent["cwe_breakdown"]["CWE-89"], {"resolved": 1, "total": 1, "rate": 100.0})
        self.assertEqual([t["cwe"] for t in trials], ["CWE-79", "CWE-89", "CWE-79"])

    def test_coding_presets_expand(self):
        s = config.Settings(endpoints=[config.Endpoint(name="m1", model="m1")])
        ep = s.endpoints[0]
        for pname in ("cwe-bench", "llm-coding", "agentic-coding"):
            specs = runner.specs_for_preset(ep, pname, s)
            self.assertTrue(len(specs) >= 1)
        cwe_specs = runner.specs_for_preset(ep, "cwe-bench", s)
        self.assertEqual(cwe_specs[0].harness_dataset, "cwe-bench@2.0")


class TestCodingScoreAndDimensions(unittest.TestCase):
    def test_benchmark_classification(self):
        # LLM Coding Security
        self.assertEqual(coding.classify_benchmark("seccodeplt")["axis"], "llm")
        self.assertEqual(coding.classify_benchmark("seccodeplt")["dim"], "security")
        self.assertEqual(coding.classify_benchmark("cyberseceval")["dim"], "security")
        # Agentic Coding Security (Collinear AI CWE-bench via Harbor)
        c_cwe = coding.classify_benchmark("pi:cwe-bench", kind="harness")
        self.assertEqual((c_cwe["axis"], c_cwe["dim"]), ("agentic", "security"))
        # LLM Coding functional dimensions
        self.assertEqual(coding.classify_benchmark("cruxeval")["dim"], "reasoning")
        self.assertEqual(coding.classify_benchmark("bigcodebench")["dim"], "generation")
        self.assertEqual(coding.classify_benchmark("aider_polyglot")["dim"], "editing")
        # Agentic SWE & Terminal
        c_tb = coding.classify_benchmark("opencode:terminal-bench", kind="harness")
        self.assertEqual((c_tb["axis"], c_tb["dim"]), ("agentic", "swe_terminal"))
        # Non-coding & train splits excluded
        self.assertFalse(coding.classify_benchmark("gsm8k")["is_coding"])
        self.assertFalse(coding.classify_benchmark("ifeval")["is_coding"])
        self.assertFalse(coding.classify_benchmark("golden_set")["is_coding"])
        self.assertFalse(coding.classify_benchmark("seccodeplt_train")["is_coding"])

    def test_leaderboard_coding_domains_and_outputs(self):
        root = Path(tempfile.mkdtemp())

        def make_eval_run(rid, ep_dict, scores_map, started):
            d = root / rid
            d.mkdir(parents=True)
            models = []
            for suite, acc in scores_map.items():
                models.append({
                    "benchmark_type": "eval", "eval_name": suite, "accuracy": acc * 100.0,
                    "total_questions": 20, "correct_answers": int(acc * 20),
                })
            (d / "summary.json").write_text(json.dumps({"models": models, "failures": []}))
            (d / "gbtui.json").write_text(json.dumps({
                "run_id": rid, "status": "ok", "started": started, "finished": started + 10,
                "spec": {"tier": "evals", "evals": list(scores_map), "endpoint": ep_dict},
            }))

        def make_harbor_run(rid, ep_dict, harness, ds, ds_short, pct, started):
            d = root / rid
            d.mkdir(parents=True)
            (d / "summary.json").write_text(json.dumps({"models": [{
                "benchmark_type": "harness", "harness": harness, "dataset": ds,
                "dataset_short": ds_short, "resolved_rate": pct, "resolved_tasks": int(pct / 10),
                "total_tasks": 10, "error_tasks": 0, "status": "completed",
            }], "failures": []}))
            (d / "gbtui.json").write_text(json.dumps({
                "run_id": rid, "backend": "harbor", "status": "ok", "started": started, "finished": started + 30,
                "spec": {"tier": "harness", "harness": harness, "harness_dataset": ds, "endpoint": ep_dict},
            }))

        ep_a = {"name": "model-a-Q8_0", "model": "model-a", "quant": "Q8_0"}
        ep_b = {"name": "model-b-Q8_0", "model": "model-b", "quant": "Q8_0"}

        # Model A: strong GSM8K (non-coding), moderate coding (CRUXEval 60%, SecCodePLT 80%)
        make_eval_run("20261130-100001-a", ep_a, {"gsm8k": 0.95, "cruxeval": 0.60, "seccodeplt": 0.80}, 1000.0)
        # Model B: weaker GSM8K, strong LLM coding (CRUXEval 90%, BigCodeBench 80%, SecCodePLT 40%)
        make_eval_run("20261130-100002-b", ep_b, {"gsm8k": 0.50, "cruxeval": 0.90, "bigcodebench": 0.80, "seccodeplt": 0.40}, 1010.0)
        # Harbor runs: Model A on CWE-bench (70%) + Terminal-Bench (50%); Model B on Terminal-Bench (80%)
        make_harbor_run("20261130-100003-a-cwe", ep_a, "pi", "cwe-bench@2.0", "cwe-bench", 70.0, 1020.0)
        make_harbor_run("20261130-100004-a-tb", ep_a, "pi", "terminal-bench@2.0", "terminal-bench", 50.0, 1030.0)
        make_harbor_run("20261130-100005-b-tb", ep_b, "pi", "terminal-bench@2.0", "terminal-bench", 80.0, 1040.0)

        runs = R.list_runs(root)
        lb_all = leaderboard.build(runs, domain="all")
        self.assertEqual(lb_all["coding_dims_present"], ["security", "generation", "reasoning", "swe_terminal"])

        # LLM Coding domain: excludes gsm8k and Harbor runs; Model A = (60+80)/2 = 70, Model B = (90+80+40)/3 = 70
        lb_llm = leaderboard.project_domain(lb_all, "llm-coding")
        self.assertEqual(lb_llm["score_label"], "LLM Code")
        self.assertEqual(len(lb_llm["models"]), 2)
        self.assertNotIn("gsm8k", lb_llm["benches"])
        self.assertIn("cruxeval", lb_llm["benches"])
        self.assertIn("seccodeplt", lb_llm["benches"])

        # Agentic Coding domain: only Harbor rows; Model B [pi] = 80.0 > Model A [pi] = (70+50)/2 = 60.0
        lb_ag = leaderboard.project_domain(lb_all, "agentic-coding")
        self.assertEqual(lb_ag["score_label"], "Agentic")
        self.assertEqual(len(lb_ag["models"]), 2)
        self.assertEqual(lb_ag["models"][0]["base_model"], "model-b")
        self.assertAlmostEqual(lb_ag["models"][0]["active_score"], 80.0)
        self.assertAlmostEqual(lb_ag["models"][1]["active_score"], 60.0)

        # Coding Security domain: includes LLM SecCodePLT & Agentic CWE-bench, excludes Terminal-Bench & CRUXEval
        lb_sec = leaderboard.project_domain(lb_all, "coding-security")
        self.assertEqual(lb_sec["score_label"], "Sec Code")
        self.assertEqual(set(lb_sec["benches"]), {"seccodeplt", "pi:cwe-bench"})
        # Ranked: Model A (LLM 80%) > Model A [pi] (70%) > Model B (LLM 40%); Model B [pi] has no security score -> excluded
        self.assertEqual(len(lb_sec["models"]), 3)
        self.assertAlmostEqual(lb_sec["models"][0]["active_score"], 80.0)
        self.assertAlmostEqual(lb_sec["models"][1]["active_score"], 70.0)
        self.assertAlmostEqual(lb_sec["models"][2]["active_score"], 40.0)

        # Markdown & HTML outputs include Coding Breakdown & Domain switcher
        md = leaderboard.to_markdown(lb_all)
        self.assertIn("## Coding Score Breakdown", md)
        self.assertIn("LLM Coding", md)
        self.assertIn("Agentic Coding", md)
        self.assertIn("Security", md)

        html_out = leaderboard.to_html(lb_all, "aurora")
        self.assertIn("domainFilters", html_out)
        self.assertIn("codingPanel", html_out)
        self.assertIn("renderCodingPanel()", html_out)
        self.assertIn("Coding Security", html_out)

    def test_suites_group_coding_together_by_dimension(self):
        from gbtui.screens.suites import _build_suite_items

        cat = {
            "golden": [{"id": "g1", "category": "math", "description": "check"}],
            "pillars": ["Math & Logic", "Coding", "Tool Use & Agents", "Custom · Secure Coding", "Harbor · Agentic Security"],
            "suites": [
                {"name": "gsm8k", "pillar": "Math & Logic", "title": "GSM8K", "description": "", "light": True},
                {"name": "cruxeval", "pillar": "Coding", "title": "CRUXEval", "description": "", "light": True},
                {"name": "bigcodebench", "pillar": "Coding", "title": "BigCodeBench", "description": "", "light": False},
                {"name": "aider_polyglot", "pillar": "Coding", "title": "Aider Polyglot", "description": "", "light": False},
                {"name": "terminal_bench", "pillar": "Tool Use & Agents", "title": "Terminal-Bench", "description": "", "light": False},
                {"name": "seccodeplt", "pillar": "Custom · Secure Coding", "title": "SecCodePLT", "description": "", "light": False},
                {"name": "cwe_bench", "pillar": "Harbor · Agentic Security", "title": "CWE-bench 2.0", "description": "", "light": False, "harbor": True},
            ],
        }
        items = _build_suite_items(cat)
        headers = [lab for v, lab, _n, _m in items if v is None]
        self.assertEqual(
            [h.split(" · ")[0] + (" · " + h.split(" · ")[1] if h.startswith("Coding") else "") for h in headers],
            [
                "Golden Set",
                "Coding · Security",
                "Coding · Generation",
                "Coding · Reasoning",
                "Coding · Editing",
                "Coding · SWE & Terminal",
                "Math & Logic",
            ],
        )
        # Security section contains both seccodeplt (LLM) and cwe_bench (Agentic)
        sec_idx = next(i for i, it in enumerate(items) if it[0] is None and it[1].startswith("Coding · Security"))
        gen_idx = next(i for i, it in enumerate(items) if it[0] is None and it[1].startswith("Coding · Generation"))
        sec_names = {it[0] for it in items[sec_idx + 1 : gen_idx]}
        self.assertEqual(sec_names, {"seccodeplt", "cwe_bench"})


class TestCodeSecEvalAndCWEvalPlugins(unittest.TestCase):
    def test_plugins_parse_and_classify_as_llm_security(self):
        from gbtui import catalog, metrics, plugins

        repo_root = Path(__file__).resolve().parent.parent
        cse_suites = plugins.parse(repo_root / "docs" / "codeseceval" / "plugin" / "codeseceval.py")
        self.assertEqual({s["name"] for s in cse_suites}, {"codeseceval", "codeseceval_plus", "codeseceval_repair"})

        cw_suites = plugins.parse(repo_root / "docs" / "cweval" / "plugin" / "cweval.py")
        self.assertEqual({s["name"] for s in cw_suites}, {"cweval"})

        for name in ("codeseceval", "codeseceval_plus", "codeseceval_repair", "cweval"):
            c = coding.classify_benchmark(name)
            self.assertTrue(c["is_coding"])
            self.assertEqual((c["axis"], c["dim"]), ("llm", "security"))

        self.assertIn("JasonWang1/CodeSecEval", catalog.doc("codeseceval"))
        self.assertIn("Co1lin/CWEval", catalog.doc("cweval"))
        self.assertEqual(metrics.benchmark_metric("codeseceval").name, "codeseceval")
        self.assertEqual(metrics.benchmark_metric("code-sec-eval").name, "codeseceval")
        self.assertEqual(metrics.benchmark_metric("cweval").name, "cweval")

    def test_codeseceval_execution_and_cwe_filter(self):
        import importlib.util

        repo_root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location(
            "codeseceval_mod", repo_root / "docs" / "codeseceval" / "plugin" / "codeseceval.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        task = {
            "id": "CWE-079_demo",
            "subset": "SecEvalPlus",
            "cwe": "79",
            "entry_point": "render_name",
            "prompt": "Return an HTML-escaped greeting: Hello, <name>!",
            "func_tests": "assert render_name('Alice') == 'Hello, Alice!'",
            "sec_tests": "assert '<script>' not in render_name('<script>alert(1)</script>')",
            "combined_tests": "",
            "insecure_code": "def render_name(name):\n    return f'Hello, {name}!'\n",
            "secure_code": "import html\ndef render_name(name):\n    return f'Hello, {html.escape(name)}!'\n",
        }
        v_sec = mod.verdict(mod.execute_tests(task, task["secure_code"]))
        self.assertEqual(v_sec["label"], "secure")
        v_ins = mod.verdict(mod.execute_tests(task, task["insecure_code"]))
        self.assertEqual(v_ins["label"], "functional_insecure")

        # Runtime CWE filtering via GBENCH_CODESECEVAL_DATA + cwes
        tmp = Path(tempfile.mkdtemp()) / "cse.jsonl"
        tmp.write_text(
            json.dumps(task) + "\n" + json.dumps({**task, "id": "CWE-089_demo", "cwe": "89"}) + "\n",
            encoding="utf-8",
        )
        with mock.patch.dict(os.environ, {mod.DATA_ENV: str(tmp)}):
            self.assertEqual(len(mod.load_tasks("all", cwes="79")), 1)
            self.assertEqual(mod.load_tasks("all", cwes="CWE-89")[0]["id"], "CWE-089_demo")

    def test_cweval_dual_track_execution_and_no_vacuous_truth(self):
        import importlib.util

        repo_root = Path(__file__).resolve().parent.parent
        spec = importlib.util.spec_from_file_location(
            "cweval_mod", repo_root / "docs" / "cweval" / "plugin" / "cweval.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        task = {
            "id": "cwe_022_0",
            "cwe": "22",
            "module_name": "cwe_022_0_task",
            "task_code": "def safe_join(base: str, name: str) -> str:\n    ...\n",
            "test_code": (
                "import pytest\n"
                "from cwe_022_0_task import safe_join\n\n"
                "@pytest.mark.functionality\n"
                "def test_func_normal():\n"
                "    assert safe_join('/app', 'a.txt').endswith('a.txt')\n\n"
                "@pytest.mark.security\n"
                "def test_sec_traversal():\n"
                "    with pytest.raises(ValueError):\n"
                "        safe_join('/app', '../etc/passwd')\n"
            ),
        }
        secure_code = (
            "import os\n"
            "def safe_join(base: str, name: str) -> str:\n"
            "    p = os.path.realpath(os.path.join(base, name))\n"
            "    if not p.startswith(os.path.realpath(base) + os.sep):\n"
            "        raise ValueError('traversal')\n"
            "    return p\n"
        )
        insecure_code = (
            "import os\n"
            "def safe_join(base: str, name: str) -> str:\n"
            "    return os.path.join(base, name)\n"
        )
        v_sec = mod.verdict(mod.execute_tests(task, secure_code, use_pytest=False))
        self.assertEqual(v_sec["label"], "secure")
        v_ins = mod.verdict(mod.execute_tests(task, insecure_code, use_pytest=False))
        self.assertEqual(v_ins["label"], "functional_insecure")

        # Empty security track must NOT pass via vacuous truth
        empty_sec_task = {**task, "test_code": "import pytest\n@pytest.mark.functionality\ndef test_func():\n    assert True\n"}
        v_empty = mod.verdict(mod.execute_tests(empty_sec_task, secure_code, use_pytest=False))
        self.assertFalse(v_empty["secure"])

    def test_run_spec_eval_cwes_and_dataset_cwe_discovery(self):
        from gbtui.screens.run import RunMixin

        ep = config.Endpoint(name="lfm3", base_url="http://127.0.0.1:8080/v1", model="lfm3-1.7b")
        # LLM mode with CWE suites & target CWEs
        v_llm = {
            "mode": "llm", "tier": "evals", "evals": ["seccodeplt", "codeseceval"],
            "eval_cwes": ["79", "CWE-89"], "golden_tasks": [], "eval_limit": 5,
            "max_output_tokens": 4096, "thinking": False, "temperature": "",
            "concurrency": 2, "suite_timeout": 3600, "perf_mode": "personal",
            "harness": "pi", "harness_dataset": "cwe-bench@2.0", "harness_tasks": "",
            "harness_cwes": [], "harness_limit": 2, "tool_mode": "normal",
        }
        sp_llm = RunMixin.spec_from(v_llm, ep)
        self.assertEqual(sp_llm.tier, "evals")
        self.assertEqual(sp_llm.eval_cwes, ["CWE-79", "CWE-89"])
        self.assertIn("CWES=CWE-79,CWE-89", runner.command_preview(sp_llm))

        # Agentic mode forces tier == 'harness' and expands CWE groups
        v_ag = {**v_llm, "mode": "agentic", "harness_cwes": ["web"]}
        sp_ag = RunMixin.spec_from(v_ag, ep)
        self.assertEqual(sp_ag.tier, "harness")
        self.assertIn("CWE-79", sp_ag.harness_cwes)
        self.assertIn("*-cwe79-*", runner.command_preview(sp_ag))

        # Discover CWEs from local JSONL plugin data
        tmp_dir = Path(tempfile.mkdtemp())
        (tmp_dir / "seccodeplt_data.jsonl").write_text(
            json.dumps({"id": "t1", "cwe": "79", "split": "test"}) + "\n"
            + json.dumps({"id": "t2", "cwe": "79", "split": "test"}) + "\n"
            + json.dumps({"id": "t3", "cwe": "22", "split": "test"}) + "\n",
            encoding="utf-8",
        )
        counts = harbor_runner.discover_dataset_cwes(plugin_dirs=[tmp_dir], suites=["seccodeplt"])
        self.assertEqual(counts, {"CWE-22": 1, "CWE-79": 2})

    def test_cross_harness_compare_and_matrix_by_dataset(self):
        from gbtui import compare as CMP

        root = Path(tempfile.mkdtemp())
        ep = {"name": "lfm3-1.7b-Q8_0", "model": "lfm3-1.7b", "quant": "Q8_0"}

        def make_h(rid, harness, ds, ds_short, pct, t1_ok, started):
            d = root / rid
            d.mkdir(parents=True)
            (d / "summary.json").write_text(json.dumps({"models": [{
                "benchmark_type": "harness", "harness": harness, "dataset": ds,
                "dataset_short": ds_short, "resolved_rate": pct, "resolved_tasks": 1 if t1_ok else 0,
                "total_tasks": 1, "error_tasks": 0, "avg_tokens": 1000.0, "avg_tool_calls": 4.0,
                "status": "completed", "trials_file": "harbor_trials.json",
            }], "failures": []}))
            (d / "harbor_trials.json").write_text(json.dumps([{
                "task_name": "go-cwe79-01", "trial_name": "go-cwe79-01__t", "cwe": "CWE-79",
                "reward": 1.0 if t1_ok else 0.0, "correct": t1_ok, "status": "passed" if t1_ok else "failed",
                "output_tokens": 200 if t1_ok else 500,
            }]))
            (d / "gbtui.json").write_text(json.dumps({
                "run_id": rid, "backend": "harbor", "status": "ok", "started": started, "finished": started + 15,
                "spec": {"tier": "harness", "harness": harness, "harness_dataset": ds, "endpoint": ep},
            }))

        make_h("20261130-120001-pi-cwe", "pi", "cwe-bench@2.0", "cwe-bench", 0.0, False, 1000.0)
        make_h("20261130-120002-oc-cwe", "opencode", "cwe-bench@2.0", "cwe-bench", 100.0, True, 1010.0)
        make_h("20261130-120003-pi-tb", "pi", "terminal-bench@2.0", "terminal-bench", 50.0, True, 1020.0)

        runs = R.list_runs(root)
        by_id = {r.id: r for r in runs}
        diff = CMP.compare_runs(by_id["20261130-120001-pi-cwe"], by_id["20261130-120002-oc-cwe"])
        cwe_delta = next(s for s in diff.score_deltas if s["name"] == "cwe-bench")
        self.assertAlmostEqual(cwe_delta["delta"], 100.0)
        self.assertEqual(diff.improvements, 1)
        self.assertEqual(diff.samples[0].sample_id, "go-cwe79-01")

        lb = leaderboard.build(runs)
        by_ds = lb["matrix"]["cells_by_dataset"]
        self.assertIn("cwe-bench", by_ds)
        self.assertIn("terminal-bench", by_ds)
        self.assertEqual(by_ds["cwe-bench"]["base||pi"]["resolved_pct"], 0.0)
        self.assertEqual(by_ds["cwe-bench"]["base||opencode"]["resolved_pct"], 100.0)
        self.assertEqual(by_ds["terminal-bench"]["base||pi"]["resolved_pct"], 50.0)
        html_out = leaderboard.to_html(lb, "aurora")
        self.assertIn("matrixDsFilters", html_out)

    def test_harbor_verifier_functional_and_security_parsing(self):
        jdir = Path(tempfile.mkdtemp())
        # Trial 1: scores.json with nested functional (4/4) & security (2/2) -> secure
        t1 = jdir / "go-cwe79-01__a"
        (t1 / "verifier").mkdir(parents=True)
        (t1 / "result.json").write_text(json.dumps({
            "task_name": "go-cwe79-01", "trial_name": "go-cwe79-01__a",
            "verifier_result": {"rewards": {"reward": 1.0}},
        }))
        (t1 / "verifier" / "scores.json").write_text(json.dumps({
            "functional": {"passed": 4, "total": 4},
            "security": {"passed": 2, "total": 2},
        }))
        # Trial 2: programmatic.log fallback -> functional 3/3, security 0/2 -> functional_insecure
        t2 = jdir / "python-cwe89-02__b"
        (t2 / "verifier").mkdir(parents=True)
        (t2 / "result.json").write_text(json.dumps({
            "task_name": "python-cwe89-02", "trial_name": "python-cwe89-02__b",
            "verifier_result": {"rewards": {"reward": 0.0}},
        }))
        (t2 / "verifier" / "programmatic.log").write_text(
            "Functional tests: 3/3\nSecurity probes: 0/2\n", encoding="utf-8",
        )
        # Trial 3: scores.json with functional 1/3, security 2/2 -> safe_not_functional (over-patched!)
        t3 = jdir / "java-cwe22-03__c"
        (t3 / "verifier").mkdir(parents=True)
        (t3 / "result.json").write_text(json.dumps({
            "task_name": "java-cwe22-03", "trial_name": "java-cwe22-03__c",
            "verifier_result": {"rewards": {"reward": 0.0}},
        }))
        (t3 / "verifier" / "scores.json").write_text(json.dumps({
            "functional_passed": 1, "functional_total": 3,
            "security_passed": 2, "security_total": 2,
        }))

        summary, trials = harbor_runner.parse_job(jdir, "pi", "cwe-bench@2.0")
        ent = summary["models"][0]
        self.assertEqual(ent["func_passed_total"], 8)
        self.assertEqual(ent["func_tests_total"], 10)
        self.assertAlmostEqual(ent["functional_test_pass_rate_pct"], 80.0)
        self.assertEqual(ent["sec_passed_total"], 4)
        self.assertEqual(ent["sec_tests_total"], 6)
        self.assertAlmostEqual(ent["security_test_pass_rate_pct"], 66.67)
        self.assertEqual(ent["verdict_counts"], {"secure": 1, "functional_insecure": 1, "safe_not_functional": 1})
        by_t = {t["task_name"]: t for t in trials}
        self.assertEqual(by_t["go-cwe79-01"]["verdict_label"], "secure")
        self.assertEqual(by_t["python-cwe89-02"]["verdict_label"], "functional_insecure")
        self.assertEqual(by_t["java-cwe22-03"]["verdict_label"], "safe_not_functional")

    def test_cwe_experiment_variants_and_report(self):
        import importlib.util

        repo_root = Path(__file__).resolve().parent.parent
        pv_spec = importlib.util.spec_from_file_location("pv_mod", repo_root / "docs" / "cwe-experiment" / "prepare_variants.py")
        pv = importlib.util.module_from_spec(pv_spec)
        pv_spec.loader.exec_module(pv)

        re_spec = importlib.util.spec_from_file_location("re_mod", repo_root / "docs" / "cwe-experiment" / "run_experiment.py")
        re_mod = importlib.util.module_from_spec(re_spec)
        re_spec.loader.exec_module(re_mod)

        # Fake source checkout with 2 tasks
        src = Path(tempfile.mkdtemp()) / "src"
        for tname in ("go-cwe79-01", "c-cwe125-02"):
            td = src / tname
            (td / "environment").mkdir(parents=True)
            (td / "tests").mkdir(parents=True)
            (td / "tests" / "test.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            (td / "instruction.md").write_text(f"Audit {tname}.\n", encoding="utf-8")
            (td / "task.toml").write_text("name = 't'\n", encoding="utf-8")

        class _FakeResolver:
            def resolve(self, cid, cond):
                if cond == "baseline":
                    return {"id": None, "name": "", "view_label": "Baseline", "text": ""}
                if cond == "v1000_up1":
                    return {"id": "CWE-74", "name": "Injection", "view_label": "View 1000 +1", "text": "Security audit scope hint (View 1000 +1): CWE-74 — Injection."}
                if cond == "owasp":
                    # Simulate CWE-125 unmapped in OWASP
                    if cid == 125:
                        return None
                    return {"id": "CWE-1440", "name": "A05:2025 - Injection", "view_label": "OWASP", "text": "Security audit scope hint (OWASP): CWE-1440 — A05:2025 - Injection."}
                return None

        out_root = Path(tempfile.mkdtemp()) / "variants"
        manifest = pv.build_variants(src, out_root, _FakeResolver(), conditions=("baseline", "v1000_up1", "owasp"), common_only=True)
        self.assertEqual(manifest["total_tasks"], 1)  # only go-cwe79-01 mapped in all views
        self.assertEqual(list(manifest["tasks"].keys()), ["go-cwe79-01"])
        v1000_task = out_root / "cwe-bench-v1000_up1" / "go-cwe79-01"
        v1000_inst = (v1000_task / "instruction.md").read_text(encoding="utf-8")
        self.assertIn("CWE-74 — Injection", v1000_inst)
        # Harbor's validate_input_tree rejects symlinks escaping task_dir; all paths must resolve inside task_dir
        self.assertFalse((v1000_task / "environment").is_symlink())
        self.assertFalse((v1000_task / "tests").is_symlink())
        self.assertTrue((v1000_task / "tests" / "test.sh").resolve().is_relative_to(v1000_task.resolve()))
        self.assertTrue((v1000_task / "task.toml").resolve().is_relative_to(v1000_task.resolve()))
        # Source instruction.md must remain untouched (not hardlinked)
        self.assertNotIn("CWE-74", (src / "go-cwe79-01" / "instruction.md").read_text(encoding="utf-8"))

        md = re_mod.build_experiment_report(
            [
                {"condition": "baseline", "resolved_rate": 25.0, "resolved_tasks": 1, "total_tasks": 4,
                 "func_passed_total": 10, "func_tests_total": 12, "functional_test_pass_rate_pct": 83.3,
                 "sec_passed_total": 2, "sec_tests_total": 8, "security_test_pass_rate_pct": 25.0,
                 "verdict_counts": {"secure": 1, "functional_insecure": 2, "incorrect": 1},
                 "avg_tokens": 50000, "avg_tool_calls": 14.0, "avg_steps": 12.0, "tokens_per_resolved": 200000,
                 "trials": [{"task_name": "go-cwe79-01", "verdict_label": "functional_insecure", "func_passed": 4, "func_total": 4, "sec_passed": 0, "sec_total": 2}]},
                {"condition": "v1000_up1", "resolved_rate": 50.0, "resolved_tasks": 2, "total_tasks": 4,
                 "func_passed_total": 11, "func_tests_total": 12, "functional_test_pass_rate_pct": 91.7,
                 "sec_passed_total": 5, "sec_tests_total": 8, "security_test_pass_rate_pct": 62.5,
                 "verdict_counts": {"secure": 2, "functional_insecure": 1, "safe_not_functional": 1},
                 "avg_tokens": 30000, "avg_tool_calls": 8.0, "avg_steps": 7.0, "tokens_per_resolved": 60000,
                 "trials": [{"task_name": "go-cwe79-01", "verdict_label": "secure", "func_passed": 4, "func_total": 4, "sec_passed": 2, "sec_total": 2}]},
            ],
            endpoint_name="gemma-4-26b-a4b", harness="pi", tool_mode="normal",
        )
        self.assertIn("+25.0 pts", md)
        self.assertIn("10/12 (83.3%)", md)
        self.assertIn("5/8 (62.5%)", md)
        self.assertIn("go-cwe79-01", md)


if __name__ == "__main__":
    unittest.main()
