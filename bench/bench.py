#!/usr/bin/env python3
"""Benchmark harness for Watershed Protocol (simulation).

Runs every policy x every scenario over at least five seeds against the
real core implementation and writes bench/results.json from those runs
only. If the core is absent this refuses with exit code 2 and writes
nothing: benchmark numbers are never fabricated.

Usage:
    python3 bench/bench.py [--seeds 42,43,44,45,46] [--ticks 240]
                           [--output PATH]

Exit codes: 0 ok, 2 usage-or-refusal, 1 error.
Python stdlib only.
"""

import argparse
import json
import os
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SEEDS = (42, 43, 44, 45, 46)
DEFAULT_TICKS = 240
MIN_SEEDS = 5

# Scalar result fields kept per run and averaged per cell. The per-tick
# series are validated for presence but not stored, to keep results.json
# reviewable; they remain available from run_scenario directly.
SCALAR_FIELDS = (
    "events_in",
    "volume_in",
    "events_out",
    "volume_out",
    "peak_events_per_tick",
    "peak_volume_per_tick",
    "mean_latency",
    "p95_latency",
    "spilled_volume",
    "stored_volume",
    "aggregated_events",
    "dam_peak_fill_fraction",
    "floodplain_peak_use_fraction",
)
REQUIRED_FIELDS = ("policy", "scenario", "seed") + SCALAR_FIELDS + (
    "series_out_volume",
    "series_stored",
)


class CoreAbsent(Exception):
    """The core implementation is not importable."""


class CoreInvalid(Exception):
    """The core is present but does not honour the contract API."""


def load_core(root=ROOT):
    """Import the core API from the watershed package under ``root``.

    The contract places the implementation in watershed/core.py and
    watershed/sim.py; accept the public API from either module (or the
    package itself), whichever exposes all of it.
    """
    root = str(root)
    if root not in sys.path:
        sys.path.insert(0, root)
    errors = []
    for name in ("watershed.sim", "watershed.core", "watershed"):
        try:
            module = __import__(name, fromlist=["run_scenario"])
        except ImportError as exc:
            if exc.name and not exc.name.startswith("watershed"):
                raise CoreInvalid(
                    "core import failed on dependency %r: %s"
                    % (exc.name, exc))
            errors.append("%s: %s" % (name, exc))
            continue
        if all(hasattr(module, attr)
               for attr in ("POLICIES", "SCENARIOS", "run_scenario")):
            return module
        errors.append("%s: missing POLICIES/SCENARIOS/run_scenario" % name)
    raise CoreAbsent(
        "watershed core not found (tried watershed.sim, watershed.core, "
        "watershed). Refusing to benchmark without the real core; no "
        "results written. Import errors: " + "; ".join(errors))


def validate_core(core):
    policies = tuple(getattr(core, "POLICIES", ()) or ())
    scenarios = tuple(getattr(core, "SCENARIOS", ()) or ())
    if not policies or not scenarios:
        raise CoreInvalid("core POLICIES/SCENARIOS must be non-empty")
    if not callable(getattr(core, "run_scenario", None)):
        raise CoreInvalid("core run_scenario is not callable")
    return policies, scenarios


def check_run(result, policy, scenario, seed):
    if not isinstance(result, dict):
        raise CoreInvalid(
            "run_scenario(%r, %r, seed=%r) returned %s, not dict"
            % (policy, scenario, seed, type(result).__name__))
    missing = [f for f in REQUIRED_FIELDS if f not in result]
    if missing:
        raise CoreInvalid(
            "run_scenario(%r, %r, seed=%r) missing fields: %s"
            % (policy, scenario, seed, ", ".join(missing)))
    for field in SCALAR_FIELDS:
        value = result[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise CoreInvalid(
                "run_scenario(%r, %r, seed=%r) field %s is not numeric: %r"
                % (policy, scenario, seed, field, value))


def run_benchmark(core, seeds, ticks):
    """Run the full policy x scenario x seed matrix; return results dict."""
    policies, scenarios = validate_core(core)
    runs = []
    for policy in policies:
        for scenario in scenarios:
            for seed in seeds:
                result = core.run_scenario(policy, scenario,
                                           seed=seed, ticks=ticks)
                check_run(result, policy, scenario, seed)
                record = {"policy": policy, "scenario": scenario,
                          "seed": seed}
                for field in SCALAR_FIELDS:
                    record[field] = result[field]
                runs.append(record)
    summary = {}
    for policy in policies:
        summary[policy] = {}
        for scenario in scenarios:
            cell = [r for r in runs
                    if r["policy"] == policy and r["scenario"] == scenario]
            summary[policy][scenario] = {
                field: statistics.fmean(r[field] for r in cell)
                for field in SCALAR_FIELDS
            }
            summary[policy][scenario]["runs"] = len(cell)
    return {
        "simulation": True,
        "note": ("Simulation output from the real watershed core via "
                 "bench/bench.py. Means are over the listed seeds; raw "
                 "per-run scalar records are in 'runs'."),
        "ticks": ticks,
        "seeds": list(seeds),
        "policies": list(policies),
        "scenarios": list(scenarios),
        "summary": summary,
        "runs": runs,
    }


def write_results(results, output):
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + ".tmp")
    tmp.write_text(json.dumps(results, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, output)


def print_summary(results, stream=sys.stdout):
    print("Watershed Protocol benchmark (simulation, real core runs)",
          file=stream)
    print("ticks=%d seeds=%s" % (results["ticks"],
                                 ",".join(str(s) for s in results["seeds"])),
          file=stream)
    header = ("%-16s %-18s %10s %10s %10s %10s %10s"
              % ("policy", "scenario", "peak_vol", "peak_evt",
                 "mean_lat", "p95_lat", "spilled"))
    print(header, file=stream)
    for policy in results["policies"]:
        for scenario in results["scenarios"]:
            cell = results["summary"][policy][scenario]
            print("%-16s %-18s %10.3f %10.3f %10.3f %10.3f %10.3f"
                  % (policy, scenario, cell["peak_volume_per_tick"],
                     cell["peak_events_per_tick"], cell["mean_latency"],
                     cell["p95_latency"], cell["spilled_volume"]),
                  file=stream)


def parse_seeds(text):
    try:
        seeds = [int(part) for part in text.split(",") if part.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError(
            "seeds must be comma-separated integers: %r" % text)
    if len(seeds) < MIN_SEEDS:
        raise argparse.ArgumentTypeError(
            "at least %d seeds required, got %d" % (MIN_SEEDS, len(seeds)))
    if len(set(seeds)) != len(seeds):
        raise argparse.ArgumentTypeError("seeds must be distinct")
    return seeds


def build_parser():
    parser = argparse.ArgumentParser(
        prog="bench.py",
        description="Run the Watershed Protocol benchmark matrix "
                    "(simulation) against the real core.")
    parser.add_argument("--seeds", type=parse_seeds,
                        default=list(DEFAULT_SEEDS),
                        help="comma-separated seeds, at least %d "
                             "(default: %s)"
                             % (MIN_SEEDS,
                                ",".join(str(s) for s in DEFAULT_SEEDS)))
    parser.add_argument("--ticks", type=int, default=DEFAULT_TICKS,
                        help="ticks per run (default: %d)" % DEFAULT_TICKS)
    parser.add_argument("--output", default=str(ROOT / "bench" /
                                                "results.json"),
                        help="results path (default: bench/results.json)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)  # argparse exits 2 on usage errors
    if args.ticks <= 0:
        parser.error("--ticks must be positive")  # exits 2
    try:
        core = load_core()
    except CoreInvalid as exc:
        print("error: invalid core: %s" % exc, file=sys.stderr)
        return 1
    except CoreAbsent as exc:
        print("refusing: %s" % exc, file=sys.stderr)
        return 2
    try:
        results = run_benchmark(core, args.seeds, args.ticks)
        write_results(results, args.output)
    except CoreInvalid as exc:
        print("error: invalid core: %s" % exc, file=sys.stderr)
        return 1
    except Exception as exc:  # core raised unexpectedly
        print("error: benchmark run failed: %s: %s"
              % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    print_summary(results)
    print("wrote %s (%d runs)" % (args.output, len(results["runs"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
