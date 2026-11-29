"""Custom benchmark plugins: discovery by `ast` (never imported on the host), read-only mounts, `--eval-plugins-dir`."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["GBTUI_HOME"] = tempfile.mkdtemp()
os.environ["GBTUI_CACHE"] = tempfile.mkdtemp()

from gbtui import config, plugins, runner, sandbox  # noqa: E402

PLUGIN = '''"""My bench: module summary.

Longer guide.
"""
raise SystemExit("plugins must never be executed on the host")
PILLAR = "SECURE CODING"
SUITES = {"Extra_Suite": lambda **k: None}


def run_my_bench(model_name, base_url, concurrency, **kwargs):
    """Checks one thing.

    Details.
    """


def run_helper_misnamed(x):
    pass


def execute_tests(task):
    pass
'''


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "bench.py").write_text(PLUGIN)
        (self.root / "_private.py").write_text("def run_hidden(**k): pass\n")
        (self.root / "test_bench.py").write_text("def run_hidden2(**k): pass\n")
        (self.root / "dataset_utils.py").write_text("def run_hidden3(**k): pass\n")
        (self.root / "__pycache__").mkdir()
        (self.root / "__pycache__" / "x.py").write_text("def run_hidden4(**k): pass\n")

    def test_parse_lists_suites_without_executing(self):
        s = {x["name"]: x for x in plugins.parse(self.root / "bench.py")}
        # every run_* function is a suite, like in gbench (hence: never name a helper run_*)
        self.assertEqual(set(s), {"extra_suite", "my_bench", "helper_misnamed"})
        self.assertEqual(s["my_bench"]["pillar"], "Custom · Secure Coding")
        self.assertEqual(s["my_bench"]["description"], "Checks one thing.")
        self.assertEqual(s["extra_suite"]["description"], "My bench: module summary.")
        self.assertTrue(s["my_bench"]["plugin"])

    def test_discovery_follows_gbench_skip_rules(self):
        self.assertEqual([p.name for p in plugins.files(self.root)], ["bench.py"])
        self.assertNotIn("hidden", " ".join(s["name"] for s in plugins.suites([self.root])))

    def test_syntax_error_is_ignored(self):
        bad = self.root / "broken.py"
        bad.write_text("def run_x(:\n")
        self.assertEqual(plugins.parse(bad), [])

    def test_dirs_from_settings_and_env(self):
        other = Path(tempfile.mkdtemp())
        (other / "b2.py").write_text("def run_b2(**k): pass\n")
        empty = Path(tempfile.mkdtemp())
        os.environ["GBTUI_PLUGINS"] = str(other)
        try:
            d = plugins.dirs([str(self.root), str(self.root), str(empty), "/does/not/exist"])
        finally:
            del os.environ["GBTUI_PLUGINS"]
        self.assertEqual(d, [self.root.resolve(), other.resolve()])        # deduplicated, no empty or missing
        self.assertEqual(plugins.mounts(d), [(str(self.root.resolve()), "/plugins/0"),
                                             (str(other.resolve()), "/plugins/1")])

    def test_mounts_are_read_only(self):
        argv = sandbox.run_argv("gbtui-run-1-p", 2, 2, [], mounts=[("/host/plugins", "/plugins/0")])
        self.assertIn("/host/plugins:/plugins/0:ro", argv)

    def test_gbench_args_pass_plugin_dirs_for_evals_only(self):
        ep = config.Endpoint(name="m", base_url="http://127.0.0.1:8080/v1", model="m")
        ev = runner.gbench_args(runner.RunSpec(endpoint=ep, tier="evals", evals=["my_bench"]), "/r",
                                plugin_dirs=["/plugins/0", "/plugins/1"])
        i = ev.index("--eval-plugins-dir")
        self.assertEqual(ev[i + 1:i + 3], ["/plugins/0", "/plugins/1"])
        none = runner.gbench_args(runner.RunSpec(endpoint=ep, tier="evals", evals=["gsm8k"]), "/r", plugin_dirs=[])
        self.assertNotIn("--eval-plugins-dir", none)
        golden = runner.gbench_args(runner.RunSpec(endpoint=ep, tier="golden"), "/r", plugin_dirs=["/plugins/0"])
        self.assertNotIn("--eval-plugins-dir", golden)


if __name__ == "__main__":
    unittest.main()
