"""Tests for the Watershed Protocol core simulation (Slice A)."""

import unittest

from watershed import POLICIES, SCENARIOS, run_scenario
from watershed.core import Dam, Floodplain, Parcel, aggregate
from watershed.sim import run_scenario as sim_run_scenario

EXPECTED_KEYS = {
    "policy", "scenario", "seed", "events_in", "volume_in", "events_out",
    "volume_out", "peak_events_per_tick", "peak_volume_per_tick",
    "mean_latency", "p95_latency", "spilled_volume", "stored_volume",
    "aggregated_events", "dam_peak_fill_fraction",
    "floodplain_peak_use_fraction", "series_out_volume", "series_stored",
}


class ApiTest(unittest.TestCase):
    def test_policies_and_scenarios_exact(self):
        self.assertEqual(
            POLICIES,
            ("direct", "watershed", "dam_only", "floodplain_only", "agg_only"))
        self.assertEqual(
            SCENARIOS,
            ("steady", "storm", "staggered_storms", "drought",
             "prolonged_rain"))

    def test_result_keys_exact(self):
        result = run_scenario("watershed", "storm")
        self.assertEqual(set(result), EXPECTED_KEYS)
        self.assertEqual(result["policy"], "watershed")
        self.assertEqual(result["scenario"], "storm")
        self.assertEqual(result["seed"], 42)

    def test_sim_module_exports_same_api(self):
        self.assertEqual(sim_run_scenario("direct", "steady", seed=7),
                         run_scenario("direct", "steady", seed=7))

    def test_series_lengths_and_peak_consistency(self):
        result = run_scenario("watershed", "storm", ticks=120)
        self.assertEqual(len(result["series_out_volume"]), 120)
        self.assertEqual(len(result["series_stored"]), 120)
        self.assertAlmostEqual(result["peak_volume_per_tick"],
                               max(result["series_out_volume"]))
        self.assertAlmostEqual(result["stored_volume"],
                               result["series_stored"][-1])
        self.assertAlmostEqual(sum(result["series_out_volume"]),
                               result["volume_out"], places=6)

    def test_invalid_inputs_raise_value_error(self):
        with self.assertRaises(ValueError):
            run_scenario("levees", "storm")
        with self.assertRaises(ValueError):
            run_scenario("direct", "monsoon")
        with self.assertRaises(ValueError):
            run_scenario("direct", "storm", ticks=0)
        with self.assertRaises(ValueError):
            run_scenario("direct", "storm", ticks=-5)


class ConservationTest(unittest.TestCase):
    def test_conservation_all_policies_and_scenarios(self):
        for policy in POLICIES:
            for scenario in SCENARIOS:
                with self.subTest(policy=policy, scenario=scenario):
                    r = run_scenario(policy, scenario, seed=123)
                    accounted = (r["volume_out"] + r["stored_volume"]
                                 + r["spilled_volume"])
                    self.assertAlmostEqual(r["volume_in"], accounted,
                                           places=6)

    def test_same_rain_for_every_policy(self):
        # Fair comparison: rain depends on scenario+seed, never on policy.
        results = [run_scenario(p, "storm", seed=99) for p in POLICIES]
        self.assertEqual(len({r["events_in"] for r in results}), 1)
        self.assertEqual(len({r["volume_in"] for r in results}), 1)

    def test_nonnegative_and_bounded_metrics(self):
        for policy in POLICIES:
            for scenario in SCENARIOS:
                with self.subTest(policy=policy, scenario=scenario):
                    r = run_scenario(policy, scenario)
                    self.assertGreaterEqual(r["spilled_volume"], 0.0)
                    self.assertGreaterEqual(r["stored_volume"], 0.0)
                    self.assertGreaterEqual(r["aggregated_events"], 0)
                    self.assertTrue(0.0 <= r["dam_peak_fill_fraction"] <= 1.0)
                    self.assertTrue(
                        0.0 <= r["floodplain_peak_use_fraction"] <= 1.0)

    def test_direct_has_no_storage_features(self):
        r = run_scenario("direct", "storm")
        self.assertEqual(r["spilled_volume"], 0.0)
        self.assertEqual(r["aggregated_events"], 0)
        self.assertEqual(r["dam_peak_fill_fraction"], 0.0)
        self.assertEqual(r["floodplain_peak_use_fraction"], 0.0)


class DeterminismTest(unittest.TestCase):
    def test_same_seed_same_dict(self):
        self.assertEqual(run_scenario("watershed", "staggered_storms", seed=5),
                         run_scenario("watershed", "staggered_storms", seed=5))

    def test_different_seed_different_rain(self):
        a = run_scenario("direct", "drought", seed=1)
        b = run_scenario("direct", "drought", seed=2)
        self.assertNotEqual((a["events_in"], a["volume_in"]),
                            (b["events_in"], b["volume_in"]))


class BehaviourTest(unittest.TestCase):
    def test_storm_peak_watershed_below_direct(self):
        direct = run_scenario("direct", "storm")
        watershed = run_scenario("watershed", "storm")
        self.assertLess(watershed["peak_volume_per_tick"],
                        direct["peak_volume_per_tick"])
        self.assertLess(watershed["peak_events_per_tick"],
                        direct["peak_events_per_tick"])
        # The peak reduction is bought with latency -- say so in numbers.
        self.assertGreater(watershed["mean_latency"], direct["mean_latency"])
        self.assertGreater(watershed["dam_peak_fill_fraction"], 0.0)
        self.assertGreater(watershed["floodplain_peak_use_fraction"], 0.0)

    def test_staggered_storm_peak_watershed_below_direct(self):
        direct = run_scenario("direct", "staggered_storms")
        watershed = run_scenario("watershed", "staggered_storms")
        self.assertLess(watershed["peak_volume_per_tick"],
                        direct["peak_volume_per_tick"])

    def test_aggregation_reduces_events_preserving_volume(self):
        direct = run_scenario("direct", "storm")
        agg = run_scenario("agg_only", "storm")
        self.assertLess(agg["events_out"], direct["events_out"])
        self.assertGreater(agg["aggregated_events"], 0)
        # Aggregation alone neither delays nor loses volume.
        self.assertAlmostEqual(agg["volume_out"], direct["volume_out"],
                               places=6)
        self.assertAlmostEqual(agg["peak_volume_per_tick"],
                               direct["peak_volume_per_tick"], places=6)
        self.assertAlmostEqual(agg["mean_latency"], direct["mean_latency"],
                               places=6)
        self.assertEqual(agg["spilled_volume"], 0.0)

    def test_spill_counted_under_extreme_load(self):
        # A floodplain alone cannot absorb a full storm: overflow must be
        # counted as spill, not silently dropped (conservation above).
        floodplain = run_scenario("floodplain_only", "storm")
        self.assertGreater(floodplain["spilled_volume"], 0.0)
        self.assertAlmostEqual(floodplain["floodplain_peak_use_fraction"],
                               1.0)
        # Sustained rain saturates the whole watershed: honest loss.
        prolonged = run_scenario("watershed", "prolonged_rain")
        direct = run_scenario("direct", "prolonged_rain")
        self.assertGreater(prolonged["spilled_volume"], 0.0)
        self.assertLess(prolonged["volume_out"], direct["volume_out"])
        self.assertGreater(prolonged["mean_latency"], direct["mean_latency"])

    def test_drought_latency_is_honest(self):
        # In a drought nothing queues: latency is just the 4 edge delays,
        # for direct and watershed alike -- no invented holding time.
        direct = run_scenario("direct", "drought")
        watershed = run_scenario("watershed", "drought")
        self.assertAlmostEqual(direct["mean_latency"], 4.0)
        self.assertAlmostEqual(watershed["mean_latency"], 4.0)
        self.assertAlmostEqual(watershed["volume_out"],
                               direct["volume_out"], places=6)
        self.assertEqual(watershed["spilled_volume"], 0.0)

    def test_steady_flow_not_delayed(self):
        direct = run_scenario("direct", "steady")
        watershed = run_scenario("watershed", "steady")
        self.assertAlmostEqual(watershed["mean_latency"],
                               direct["mean_latency"], places=6)
        self.assertLessEqual(watershed["peak_volume_per_tick"],
                             direct["peak_volume_per_tick"] + 1e-9)

    def test_dam_only_meters_storm_peak(self):
        direct = run_scenario("direct", "storm")
        dam = run_scenario("dam_only", "storm")
        self.assertLess(dam["peak_volume_per_tick"],
                        direct["peak_volume_per_tick"])
        self.assertEqual(dam["aggregated_events"], 0)
        self.assertEqual(dam["floodplain_peak_use_fraction"], 0.0)


class PrimitivesTest(unittest.TestCase):
    def test_aggregate_preserves_volume_and_count(self):
        parcels = [Parcel(volume=2.0, count=2.0, birth=0.0),
                   Parcel(volume=1.0, count=1.0, birth=3.0),
                   Parcel(volume=1.0, count=1.0, birth=3.0)]
        merged, merged_away = aggregate(parcels)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged_away, 2)
        self.assertAlmostEqual(merged[0].volume, 4.0)
        self.assertAlmostEqual(merged[0].count, 4.0)
        # Volume-weighted birth: (0*2 + 3*1 + 3*1) / 4.
        self.assertAlmostEqual(merged[0].birth, 1.5)

    def test_aggregate_single_parcel_unchanged(self):
        parcel = Parcel(volume=1.0, count=1.0, birth=0.0)
        merged, merged_away = aggregate([parcel])
        self.assertEqual(merged, [parcel])
        self.assertEqual(merged_away, 0)

    def test_dam_caps_release_and_spills_overflow(self):
        dam = Dam(capacity=5.0, max_release=2.0)
        spilled = dam.receive([Parcel(volume=4.0, count=4.0, birth=0.0),
                               Parcel(volume=4.0, count=4.0, birth=0.0)])
        self.assertAlmostEqual(spilled, 3.0)
        self.assertAlmostEqual(dam.stored_volume, 5.0)
        self.assertAlmostEqual(dam.peak_fill_fraction, 1.0)
        released = dam.release()
        self.assertAlmostEqual(sum(p.volume for p in released), 2.0)
        self.assertAlmostEqual(dam.stored_volume, 3.0)

    def test_floodplain_absorbs_and_returns_slowly(self):
        floodplain = Floodplain(capacity=10.0, pass_through=3.0,
                                return_rate=2.0)
        outflow, spilled = floodplain.process(
            [Parcel(volume=8.0, count=8.0, birth=0.0)])
        self.assertAlmostEqual(sum(p.volume for p in outflow), 3.0)
        self.assertAlmostEqual(spilled, 0.0)
        self.assertAlmostEqual(floodplain.stored_volume, 5.0)
        # Dry tick: stored water returns, capped by the return rate.
        outflow, spilled = floodplain.process([])
        self.assertAlmostEqual(sum(p.volume for p in outflow), 2.0)
        self.assertAlmostEqual(floodplain.stored_volume, 3.0)


if __name__ == "__main__":
    unittest.main()
