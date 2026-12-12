"""Slice B tests: SPEC, bench refusal, CLI exit codes.

Core-absence behaviour is tested in an isolated copy of bench/ + bin/
with no watershed package, so the tests stay valid after the core merges:
bench/demo/sim must refuse with exit 2 and write no results, rather than
fabricate numbers. When the real core is present in this repo, a short
sim run is exercised for real; otherwise that test skips.
"""

import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin" / "watershed"
BENCH = ROOT / "bench" / "bench.py"
SPEC = ROOT / "SPEC.md"


def run(argv, cwd=None):
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                          timeout=120)


def core_present():
    sys.path.insert(0, str(ROOT))
    for name in ("watershed.sim", "watershed.core", "watershed"):
        try:
            module = __import__(name, fromlist=["run_scenario"])
        except ImportError:
            continue
        if all(hasattr(module, a)
               for a in ("POLICIES", "SCENARIOS", "run_scenario")):
            return True
    return False


def load_bench_module():
    spec = importlib.util.spec_from_file_location("watershed_bench", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class IsolatedNoCore(unittest.TestCase):
    """bench/ + bin/ copied to a temp tree with no watershed package."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="watershed-nocore-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        (self.tmp / "bench").mkdir()
        (self.tmp / "bin").mkdir()
        shutil.copy(BENCH, self.tmp / "bench" / "bench.py")
        shutil.copy(CLI, self.tmp / "bin" / "watershed")
        os.chmod(self.tmp / "bin" / "watershed", 0o755)
        self.cli = str(self.tmp / "bin" / "watershed")
        self.bench = str(self.tmp / "bench" / "bench.py")
        # Ensure no watershed package leaks in via the environment.
        self.env = dict(os.environ)
        self.env.pop("PYTHONPATH", None)

    def run_iso(self, argv):
        return subprocess.run(argv, cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, timeout=120)

    def test_bench_refuses_without_core_and_writes_nothing(self):
        proc = self.run_iso([sys.executable, self.bench])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("refusing", proc.stderr.lower())
        self.assertFalse((self.tmp / "bench" / "results.json").exists())

    def test_cli_bench_refuses_without_core(self):
        proc = self.run_iso([sys.executable, self.cli, "bench"])
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertFalse((self.tmp / "bench" / "results.json").exists())

    def test_cli_demo_and_sim_refuse_without_core(self):
        for argv in (["demo"], ["sim"],
                     ["sim", "--policy", "direct", "--scenario", "steady",
                      "--seed", "7"]):
            proc = self.run_iso([sys.executable, self.cli] + argv)
            self.assertEqual(proc.returncode, 2,
                             "%r: %s%s" % (argv, proc.stdout, proc.stderr))
            self.assertIn("refusing", proc.stderr.lower())


class CliUsage(unittest.TestCase):
    def test_no_subcommand_is_usage_error(self):
        proc = run([sys.executable, str(CLI)])
        self.assertEqual(proc.returncode, 2)

    def test_unknown_subcommand_is_usage_error(self):
        proc = run([sys.executable, str(CLI), "flood"])
        self.assertEqual(proc.returncode, 2)

    def test_unknown_policy_is_usage_error(self):
        proc = run([sys.executable, str(CLI), "sim",
                    "--policy", "not_a_policy"])
        self.assertEqual(proc.returncode, 2)

    def test_unknown_scenario_is_usage_error(self):
        proc = run([sys.executable, str(CLI), "demo",
                    "--scenario", "not_a_scenario"])
        self.assertEqual(proc.returncode, 2)

    def test_bad_seed_and_ticks_are_usage_errors(self):
        for argv in (["sim", "--seed", "abc"],
                     ["sim", "--ticks", "0"],
                     ["bench", "--ticks", "-1"]):
            proc = run([sys.executable, str(CLI)] + argv)
            self.assertEqual(proc.returncode, 2, repr(argv))

    def test_help_exits_zero(self):
        proc = run([sys.executable, str(CLI), "--help"])
        self.assertEqual(proc.returncode, 0)
        for word in ("demo", "bench", "sim"):
            self.assertIn(word, proc.stdout)

    def test_cli_is_executable(self):
        mode = CLI.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "bin/watershed not executable")
        self.assertTrue(os.access(CLI, os.X_OK))


class BenchHarness(unittest.TestCase):
    def test_too_few_seeds_is_usage_error(self):
        proc = run([sys.executable, str(BENCH), "--seeds", "1,2,3"])
        self.assertEqual(proc.returncode, 2)

    def test_duplicate_seeds_are_usage_error(self):
        proc = run([sys.executable, str(BENCH),
                    "--seeds", "1,1,2,3,4"])
        self.assertEqual(proc.returncode, 2)

    def test_matrix_and_summary_shape_with_stub_core(self):
        # Stub core exercises harness mechanics only (matrix size, means,
        # record shape). Its values are test fixtures derived from the
        # seed, never benchmark results, and nothing is written to disk.
        bench = load_bench_module()

        class StubCore:
            POLICIES = ("direct", "watershed")
            SCENARIOS = ("steady", "storm")

            @staticmethod
            def run_scenario(policy, scenario, seed=42, ticks=240):
                record = {"policy": policy, "scenario": scenario,
                          "seed": seed,
                          "series_out_volume": [0.0] * ticks,
                          "series_stored": [0.0] * ticks}
                for field in bench.SCALAR_FIELDS:
                    record[field] = float(seed)
                return record

        seeds = [11, 12, 13, 14, 15]
        results = bench.run_benchmark(StubCore, seeds, ticks=8)
        self.assertTrue(results["simulation"])
        self.assertEqual(len(results["runs"]),
                         len(StubCore.POLICIES) * len(StubCore.SCENARIOS)
                         * len(seeds))
        for policy in StubCore.POLICIES:
            for scenario in StubCore.SCENARIOS:
                cell = results["summary"][policy][scenario]
                self.assertEqual(cell["runs"], len(seeds))
                self.assertAlmostEqual(cell["volume_in"],
                                       sum(seeds) / len(seeds))
        json.dumps(results)  # must be JSON-serialisable

    def test_incomplete_core_record_is_rejected(self):
        bench = load_bench_module()

        class BrokenCore:
            POLICIES = ("direct",)
            SCENARIOS = ("steady",)

            @staticmethod
            def run_scenario(policy, scenario, seed=42, ticks=240):
                return {"policy": policy, "scenario": scenario,
                        "seed": seed}

        with self.assertRaises(bench.CoreInvalid):
            bench.run_benchmark(BrokenCore, [1, 2, 3, 4, 5], ticks=8)

    def test_no_committed_results_without_core(self):
        # In this slice the core is absent, so results.json must not exist
        # as a committed artefact. After integration merges the core and
        # runs the bench for real, this test skips instead of failing.
        if core_present():
            self.skipTest("core present; results.json may be produced by "
                          "a real bench run at integration")
        self.assertFalse((ROOT / "bench" / "results.json").exists())


class SpecDocument(unittest.TestCase):
    def test_spec_exists_and_is_honest(self):
        text = SPEC.read_text(encoding="utf-8")
        lowered = text.lower()
        self.assertIn("not an ietf", lowered)
        self.assertIn("simulation", lowered)
        for topic in ("dam", "floodplain", "aggregation", "spill",
                      "conservation", "upstream flooding", "dam gaming",
                      "aggregation hiding", "measurement", "honest limits"):
            self.assertIn(topic, lowered, topic)
        for policy in ("direct", "watershed", "dam_only",
                       "floodplain_only", "agg_only"):
            self.assertIn(policy, text)
        for scenario in ("steady", "storm", "staggered_storms", "drought",
                         "prolonged_rain"):
            self.assertIn(scenario, text)


class RealCoreWhenPresent(unittest.TestCase):
    def test_sim_runs_against_real_core(self):
        if not core_present():
            self.skipTest("core absent in this slice; refusal paths are "
                          "covered by IsolatedNoCore")
        proc = run([sys.executable, str(CLI), "sim", "--policy", "direct",
                    "--scenario", "steady", "--seed", "42",
                    "--ticks", "24"])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("simulation", proc.stdout.lower())


if __name__ == "__main__":
    unittest.main()
