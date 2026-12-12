# Watershed Protocol

Data catchment: events flow downhill through tributaries, dams hold back
floods, floodplains absorb bursts, confluences aggregate same-tick events.
Smooth the flood, pay in waiting time, count every spill.

**Live demo:** https://geltraxgt.github.io/watershed-protocol/
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Demo](docs/screenshots/demo.png)
![Storm](docs/screenshots/storm.gif)

> Simulation, labelled everywhere. Numbers below are from the real core via
> `bench/bench.py` (5 seeds, 240 ticks, identical seeded rain per policy);
> they measure the mechanism in this model, not a production stream processor.

## Design

- 4 headwater sources → 4 tributaries (dam, then floodplain) → 2 pair
  confluences → main-stem confluence → outlet; 1-tick travel delay per edge.
- **Dam:** capacity 180, max release 6 volume/tick/tributary, FIFO metering;
  overflow spills from the tail — counted, never delivered, never silent.
- **Floodplain:** capacity 150, pass-through 3/tick, excess absorbed, slow
  return ≤2/tick; overflow spills, counted.
- **Confluence aggregation:** same-tick arrivals merge into one parcel
  preserving total volume, event-count metadata and volume-weighted birth
  tick (so latency stays honest).
- Conservation is exact: `volume_in = volume_out + stored + spilled`.
- Policies: `direct` (delay only), `watershed` (all three mechanisms), and
  ablations `dam_only`, `floodplain_only`, `agg_only`.

## Benchmark (real run, `bench/results.json`, means over seeds 42–46)

| scenario | policy | peak vol/tick | peak events/tick | mean latency | p95 | spilled |
|---|---|---:|---:|---:|---:|---:|
| steady | direct / watershed | 8.44 / 8.44 | 8 / 1 | 4.0 / 4.0 | 4 / 4 | 0 / 0 |
| storm | direct | 48.65 | 48 | 4.0 | 4.0 | 0 |
| storm | **watershed** | **12.00** | **1** | 25.8 | 57.1 | 0 |
| staggered_storms | direct / watershed | 15.49 / 10.07 | 15 / 1 | 4.0 / 18.0 | 4 / 27.4 | 0 / 0 |
| drought | direct / watershed | 3.21 / 3.21 | 3.6 / 1 | 4.0 / 4.0 | 4 / 4 | 0 / 0 |
| prolonged_rain | direct | 24.75 | 24 | 4.0 | 4.0 | 0 |
| prolonged_rain | watershed | 12.00 | 1 | 32.1 | 120.3 | **1313.9** |

Ablations (storm): dam_only peak 24.0 vol, latency 9.8, no spill;
floodplain_only peak 12.0 but spills 119.9 and p95 75; agg_only collapses
event count (48 → 1) while peak volume is unchanged (48.65) — aggregation
hides count, not volume.

## Honest reading

- In a storm the watershed cuts downstream peak volume ~4× (48.65 → 12.00)
  and peak events 48 → 1, at ~6.5× mean latency. That trade is the protocol.
- **Prolonged rain is the honest loss:** storage saturates, watershed spills
  1313.9 volume units direct never loses, with p95 latency 120 ticks.
  Dams and floodplains buy time against bursts, not capacity against climate.
- Steady and drought: peak volume identical to direct — the mechanisms only
  earn their keep under burst; aggregation still cuts event count for free.
- Staggered storms: watershed peak (10.07) is slightly worse than dam_only
  (9.25) — floodplain return can coincide with another tributary's storm.
- Constants are chosen, not fitted; rain shapes are invented; one catchment,
  no backpressure signalling upstream, no fairness between tributaries,
  aggregation can hide a poisoned event inside a healthy aggregate (SPEC
  discusses), spill is counted but the spilled data is still gone.

## Run it

```sh
./bin/watershed demo
./bin/watershed sim --policy watershed --scenario storm --seed 42
./bin/watershed bench        # rewrites bench/results.json from real runs
python3 -m unittest discover -s tests
```

Exit codes: 0 ok, 2 usage/refusal (bench refuses without core — nothing is
fabricated), 1 error.

## Layout

`watershed/` core+sim · `SPEC.md` · `bench/` · `bin/watershed` CLI ·
`web/` self-contained demo (in-browser simulation, mirrors rules
qualitatively) · `CONTRACT.md` binding slice contract · MIT licence.
