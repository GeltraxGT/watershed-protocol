# Watershed Protocol — binding contract

Simulation, labelled everywhere. Python stdlib only. Deterministic per seed.
Never fabricate benchmark results: bench refuses (exit 2) if core absent.

## Model
Data catchment: headwater sources -> tributaries -> confluences -> main stem
-> outlet. Events have volume. Dams hold back floods (capacity + max release
per tick). Floodplains absorb bursts (capacity, slow return). Confluences
aggregate events arriving in the same tick into one aggregate preserving total
volume and count metadata. Edges have travel delay. Overflow/spill is counted,
never silently dropped. Conservation: volume_in = volume_out + stored + spilled
(within float tolerance) at end of run accounting.

## Slice A (core) — watershed/core.py, watershed/sim.py, tests/test_core.py
Public API (binding for Slice B):
- `POLICIES = ("direct", "watershed", "dam_only", "floodplain_only", "agg_only")`
- `SCENARIOS = ("steady", "storm", "staggered_storms", "drought", "prolonged_rain")`
- `run_scenario(policy, scenario, seed=42, ticks=240) -> dict` with keys:
  policy, scenario, seed, events_in, volume_in, events_out, volume_out,
  peak_events_per_tick, peak_volume_per_tick, mean_latency, p95_latency,
  spilled_volume, stored_volume, aggregated_events (events merged away),
  dam_peak_fill_fraction, floodplain_peak_use_fraction,
  series_out_volume (list per tick), series_stored (list per tick)
- direct = no dams/floodplains/aggregation (travel delay only).
- watershed = dams + floodplains + aggregation. Ablations isolate each.
- Invalid policy/scenario raises ValueError. Deterministic: same seed, same dict.
- Tests: conservation, determinism, storm peak watershed < direct,
  aggregation reduces events_out preserving volume, spill counted under
  extreme storm, drought latency honest, invalid inputs.

## Slice B (SPEC/bench/CLI) — SPEC.md, bench/bench.py, bin/watershed, tests/test_bench_cli.py
- RFC-style SPEC.md (explicitly not IETF): catchment model, dams, floodplains,
  confluence aggregation, spill semantics, abuse (upstream flooding, dam
  gaming, aggregation hiding), measurement rules, honest limits.
- bench/bench.py: all policies x scenarios, >=5 seeds, writes bench/results.json
  ONLY from real core runs; refuses exit 2 without core. No committed results
  until integration runs it against merged core.
- bin/watershed demo|bench|sim [--policy P] [--scenario S] [--seed N],
  exit 0 ok / 2 usage-or-refusal / 1 error. Executable bit set.

## Slice C (demo) — web/index.html, web/watershed.js, web/style.css (or inline), tests/test_demo.py
- Self-contained, zero external resources. Watershed map: tributaries merging,
  dam levels, floodplain filling, storm button, policy toggle
  (direct vs watershed) on same seeded rain, downstream peak/latency counters
  in words, honest "in-browser simulation" label, loading state,
  keyboard + prefers-reduced-motion support, status not colour-alone.
- Root index.html redirects to web/.

## Integration
Real benchmark, screenshots/GIF (headless Chromium, unique port, ffmpeg),
full README with honest losses, exec-bit fix if API push drops it,
fresh-clone tests, CI green final main, Pages 200 by curl.
