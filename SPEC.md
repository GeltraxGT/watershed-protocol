# Watershed Protocol — Specification

```text
Document:        Watershed Protocol simulation specification
Status:          Experimental, simulation only
Category:        Informational (local project document)
```

> **This is not an IETF RFC.** It is an RFC-style project specification
> written for readability. It has not been submitted to, reviewed by, or
> published by the IETF, it claims no standards status, and it assigns no
> protocol numbers, registries, or wire formats.
>
> **This is a simulation.** "Watershed", "dam", "floodplain", and related
> terms are metaphors for data-flow control mechanisms. Nothing here is a
> model of real hydrology, and no result from this simulation is evidence
> about a real river, a real network, or a production system.

The binding implementation contract for this repository is `CONTRACT.md`.
Where this specification and `CONTRACT.md` disagree, `CONTRACT.md` wins and
this document should be corrected.

The key words **MUST**, **MUST NOT**, **SHOULD**, and **MAY** in this
document describe requirements of this project only. They carry no IETF
meaning here.

## 1. Abstract

Watershed Protocol is a discrete-tick simulation of event flow through a
data catchment. Events enter at headwater sources, travel along tributaries
with per-edge delay, pass confluences where same-tick arrivals may be
aggregated, and reach a single outlet through a main stem. Two storage
mechanisms can reshape the flow on the way: dams, which hold volume back
subject to a capacity and a maximum release per tick, and floodplains,
which absorb bursts into capacity that returns slowly. Overflow is spilled
and counted, never silently dropped.

The simulation exists to make one trade-off measurable: reshaping a bursty
arrival stream can lower the downstream peak, at the cost of added latency,
finite storage, and — when storage saturates — spill. Whether that trade
is worth it in any given scenario is a measurement question, answered only
by running the benchmark against the real core (Section 11). This
specification asserts no performance numbers of its own.

## 2. Terminology

- **Tick**: one discrete simulation step. Latency and delay are measured
  in ticks, not wall-clock time.
- **Event**: a unit of input carrying a **volume**. Events are counted
  (`events_in`, `events_out`) and their volumes summed (`volume_in`,
  `volume_out`) separately; the two are not interchangeable.
- **Headwater source**: an entry point where scenario-generated events
  enter the catchment.
- **Tributary**: a path from a source toward a confluence or the main stem.
- **Edge**: a connection with a travel delay, measured in ticks. An event
  entering an edge arrives at the far end after that delay.
- **Confluence**: a junction where tributaries merge. Under aggregation
  policies, events arriving at a confluence in the same tick are combined
  (Section 7).
- **Main stem**: the final path from the last confluence to the outlet.
- **Outlet**: the single exit point. Everything delivered is measured here.
- **Dam**: a storage element with a capacity and a maximum release per
  tick (Section 5).
- **Floodplain**: a storage element with a capacity and a slow return
  (Section 6).
- **Stored volume**: volume held inside dams and floodplains at the end of
  a run. Stored volume has not been delivered and MUST NOT be reported as
  output.
- **Spilled volume**: volume that could not be stored or passed and left
  the system as overflow (Section 8).
- **Policy**: a named configuration of mechanisms (Section 4).
- **Scenario**: a named pattern of arrivals over time (Section 4).

## 3. Catchment model

```text
headwater sources ──> tributaries ──> confluences ──> main stem ──> outlet
                          │               │
                       (dams)        (floodplains)
```

1. A scenario generates events at the headwater sources over a fixed
   number of ticks. The default run length is 240 ticks.
2. Events travel along edges, each edge imposing its travel delay. Even
   the `direct` policy, which enables no storage or aggregation, retains
   travel delay; `direct` is not zero-latency.
3. Depending on the policy, events may be held by dams, absorbed by
   floodplains, and aggregated at confluences before reaching the outlet.
4. The run ends after the configured number of ticks. Volume still in
   storage or in transit at that point is reported as stored, not as
   delivered, and not as spilled.
5. The simulation is deterministic per seed: the same policy, scenario,
   seed, and tick count MUST produce the same result. Comparisons between
   policies MUST use the same scenario, seed, and tick count, so that
   every policy faces the same generated arrivals.

Exact catchment topology, capacities, release limits, return rates, and
edge delays are parameters of the core implementation, not constants of
this specification. Any report of results SHOULD state the parameters in
force, because changing them changes the trade-off being measured.

## 4. Policies and scenarios

### 4.1 Policies

| Policy             | Dams | Floodplains | Aggregation |
| ------------------ | ---- | ----------- | ----------- |
| `direct`           | no   | no          | no          |
| `watershed`        | yes  | yes         | yes         |
| `dam_only`         | yes  | no          | no          |
| `floodplain_only`  | no   | yes         | no          |
| `agg_only`         | no   | no          | yes         |

`direct` is the baseline: travel delay only. `watershed` enables every
mechanism. The three `*_only` policies are ablations: each isolates one
mechanism so its individual effect — helpful, harmful, or neutral — can be
measured instead of assumed. A claim about a single mechanism MUST be
supported by its ablation, not only by the full `watershed` policy.

An unknown policy name MUST raise `ValueError`.

### 4.2 Scenarios

| Scenario           | Arrival pattern (qualitative)                    |
| ------------------ | ------------------------------------------------ |
| `steady`           | roughly even arrivals across the run             |
| `storm`            | a concentrated burst                             |
| `staggered_storms` | bursts arriving at different times               |
| `drought`          | sparse arrivals                                  |
| `prolonged_rain`   | elevated arrivals sustained over the run         |

These descriptions are qualitative. The exact arrival generation for each
scenario is defined by the core implementation and seeded; this document
deliberately does not invent rates or volumes for them. An unknown
scenario name MUST raise `ValueError`.

The scenario set is chosen to include cases where storage has little or
nothing to do (`steady`, `drought`) and cases designed to saturate it
(`storm`, `prolonged_rain`). Reporting only favourable scenarios is a
measurement violation (Section 11).

## 5. Dams

A dam is a bounded buffer on a flow path:

- It has a **capacity**: the maximum volume it can hold.
- It has a **maximum release per tick**: the most volume it may pass
  downstream in one tick, regardless of how much it holds.
- Volume arriving faster than the release limit accumulates. When the dam
  is full and more volume arrives than can be released, the excess spills
  (Section 8); it MUST NOT vanish and MUST NOT be queued beyond capacity.
- `dam_peak_fill_fraction` reports the highest fill level reached during
  the run, as a fraction of capacity. A value at or near full capacity
  means the dam saturated during the run and its peak-shaving effect was
  bounded by storage, not by the release limit.

A dam reshapes flow; it does not create downstream capacity. Volume held
back is volume delivered later, still stored at end of run, or spilled.

## 6. Floodplains

A floodplain is a burst absorber beside the flow path:

- It has a **capacity**: the maximum volume it can absorb.
- Absorbed volume **returns slowly** to the flow over subsequent ticks,
  rather than being released at a dam-style capped rate on demand.
- When the floodplain is full, further burst volume cannot be absorbed; it
  continues downstream or spills according to the core's accounting, and
  in either case MUST be counted.
- `floodplain_peak_use_fraction` reports the highest use reached during
  the run, as a fraction of capacity. Saturation means later bursts in the
  same run met a floodplain that had not yet drained.

Because return is slow, a floodplain that absorbed an early burst may
still be occupied when a later burst arrives. `staggered_storms` exists to
expose exactly that interaction.

## 7. Confluence aggregation

Under an aggregation policy, events arriving at a confluence in the same
tick are combined into a single aggregate event before continuing
downstream.

- Aggregation MUST preserve total volume: the aggregate's volume is the
  sum of its constituents' volumes.
- Aggregation MUST preserve count metadata: the aggregate records how many
  original events it represents.
- `aggregated_events` counts events merged away — constituents minus
  aggregates produced. Aggregation therefore reduces `events_out` while
  leaving `volume_out` unchanged, apart from any spill or storage effects
  elsewhere in the system.
- Aggregation does not reduce volume and MUST NOT be described as
  compression, deduplication, or load shedding. It reduces event count,
  which helps only a downstream consumer whose cost is per event rather
  than per unit volume.
- Aggregation loses per-event granularity downstream: individual arrival
  identity, ordering within the tick, and per-event latency are no longer
  observable at the outlet. How an aggregate's latency is attributed in
  `mean_latency` and `p95_latency` MUST be documented by the core
  implementation, because different attributions give different numbers
  for the same run.

## 8. Spill semantics

Spill is overflow: volume that arrived when the storage and release
capacity in front of it was exhausted.

- Spilled volume MUST be counted in `spilled_volume`. It MUST NOT be
  silently dropped, retried invisibly, or folded into stored or delivered
  volume.
- Spill is a loss from the downstream consumer's point of view and MUST be
  reported alongside any peak reduction. A policy that lowers the peak by
  spilling has not delivered the same work more smoothly; it has
  delivered less work.
- End-of-run stored volume is not spill and not delivery. Reports MUST
  keep the three categories — delivered, stored, spilled — distinct.
- Conservation MUST hold at end-of-run accounting, within floating-point
  tolerance:

  ```text
  volume_in = volume_out + stored_volume + spilled_volume
  ```

  A run that violates conservation is a bug, and results from it MUST NOT
  be published.

## 9. Result record

Each run produces a record with at least these fields:

| Field                          | Meaning                                             |
| ------------------------------ | --------------------------------------------------- |
| `policy`, `scenario`, `seed`   | what was run                                        |
| `events_in`, `volume_in`       | generated input                                     |
| `events_out`, `volume_out`     | delivered at the outlet                             |
| `peak_events_per_tick`         | worst-tick delivered event count                    |
| `peak_volume_per_tick`         | worst-tick delivered volume                         |
| `mean_latency`, `p95_latency`  | delivery latency in ticks                           |
| `spilled_volume`               | overflow, counted per Section 8                     |
| `stored_volume`                | still held at end of run                            |
| `aggregated_events`            | events merged away by aggregation                   |
| `dam_peak_fill_fraction`       | peak dam fill, fraction of capacity                 |
| `floodplain_peak_use_fraction` | peak floodplain use, fraction of capacity           |
| `series_out_volume`            | delivered volume per tick                           |
| `series_stored`                | stored volume per tick                              |

Peak fields describe the outlet, because the downstream consumer is who
the reshaping is for. Latency fields MUST be reported whenever peak fields
are: a lower peak bought with unbounded latency is not an improvement
until the latency cost is shown.

## 10. Abuse considerations

This is a simulation with no network, authentication, or multi-tenancy.
The following are the abuse shapes the model is meant to make visible, and
that any real system borrowing these mechanisms would have to address.
The simulation itself implements no defences beyond counting.

### 10.1 Upstream flooding

A source that emits far beyond its share fills shared dams and
floodplains, causing spill of other sources' volume and converting a
shared buffer into a denial-of-service amplifier. Counting spill makes
the damage visible but does not attribute it. A real deployment would need
per-source quotas or fair queueing before shared storage, and spill
accounting per source. In this simulation, `storm` and `prolonged_rain`
are the honest stand-ins: they show what saturation does, whoever caused
it.

### 10.2 Dam gaming

Whoever controls a dam's release schedule controls downstream timing. A
dam operator — or a source that can predict the release limit — can hold
volume back and release it to coincide with another tributary's peak,
recreating the flood downstream, or can starve a downstream consumer
during a drought and flush later. Release caps bound the rate but not the
timing strategy. A real deployment would need auditable release rules and
downstream-visible fill levels; `dam_peak_fill_fraction` and
`series_stored` are the simulation's minimal audit trail.

### 10.3 Aggregation hiding

Aggregation merges events and, with them, evidence. A malicious or buggy
source can hide individual events inside a large aggregate: the count
metadata says how many, but not which ones, and per-event latency and
ordering are gone. Aggregation MUST therefore never be used where
per-event accountability, ordering, or audit is required, and aggregate
count metadata MUST be preserved so the merging is at least visible in
`aggregated_events`. Treating a reduced `events_out` as reduced load,
without checking `volume_out` and `aggregated_events`, is the reporting
form of this abuse.

### 10.4 Saturation timing

Floodplains drain slowly and dams release at a capped rate, so an
attacker who can time bursts — a first burst to fill storage, a second to
force spill — gets more damage than the same total volume sent evenly.
`staggered_storms` models the benign version of this pattern. Any capacity
claim based on a single burst SHOULD be re-checked against repeated
bursts.

## 11. Measurement rules

1. **Real core only.** Benchmark results MUST come from running the actual
   core implementation. `bench/bench.py` refuses with exit code 2 when
   the core is absent, and writes no results file in that case.
2. **No fabricated numbers.** No document, demo, or README in this project
   may contain a performance figure that was not produced by a benchmark
   run against the merged core. This specification contains none.
3. **Full matrix.** A benchmark run covers every policy × every scenario,
   over at least five seeds, at a stated tick count. Cherry-picked cells
   MUST NOT be presented as the result.
4. **Same rain.** Policy comparisons use identical scenario, seed, and
   tick count per cell, so arrival generation is held constant.
5. **Report the costs.** Peak figures MUST be accompanied by latency
   (mean and p95), spilled volume, stored volume, and saturation
   fractions. Losses — scenarios or policies where reshaping does not
   help, or helps only by spilling or delaying — MUST be reported with
   the wins.
6. **Raw runs kept.** The results file keeps per-run scalar records
   alongside per-cell means, so any summary figure can be traced back to
   the runs that produced it.
7. **Simulation label.** Every presentation of results MUST be labelled
   as simulation output.

## 12. Command-line interface

`bin/watershed` provides three subcommands:

```text
bin/watershed demo  [--policy P] [--scenario S] [--seed N] [--ticks T]
bin/watershed sim   [--policy P] [--scenario S] [--seed N] [--ticks T] [--json]
bin/watershed bench [--seed N] [--ticks T]
```

- `demo` runs the `direct` baseline and the selected policy (default
  `watershed`) on the same scenario and seed, and prints the comparison
  in words, labelled as simulation.
- `sim` runs one policy/scenario/seed and prints its scalar result
  record, or the full record as JSON with `--json`.
- `bench` runs the full policy × scenario matrix over at least five
  seeds derived from `--seed`, via `bench/bench.py`, and writes
  `bench/results.json`.
- Exit codes: `0` success; `2` usage error or refusal (including a
  missing core); `1` runtime error.
- Without the core implementation, `demo`, `sim`, and `bench` MUST refuse
  with exit code 2 and MUST NOT print invented figures. Usage validation
  (unknown subcommand, unknown policy or scenario, bad seed) also exits 2
  and happens before any run.

## 13. Honest limits

- **Latency is the price.** Dams and floodplains work by delaying volume.
  In scenarios with nothing to smooth, such as `drought`, that delay can
  be pure cost. The benchmark must show it, not hide it.
- **Storage is finite.** A long enough or large enough burst saturates
  every dam and floodplain, after which the system spills or passes the
  peak through. `prolonged_rain` is expected to find that boundary; where
  exactly it lies is a measurement, not a claim of this document.
- **Aggregation is not compression.** It reduces event count only, at the
  cost of per-event visibility (Sections 7 and 10.3).
- **No backpressure protocol.** Sources in this simulation do not slow
  down when storage fills; they keep emitting and the excess spills. A
  real system would need flow control this model does not specify.
- **No fairness, authentication, or isolation.** Shared storage is shared
  fate (Section 10.1). Nothing here separates one source's volume from
  another's.
- **Parameters are tuned to the scenarios.** Capacities, release limits,
  and return rates that behave well on these five scenarios say nothing
  about other arrival patterns. Generalising beyond the measured matrix
  is unsupported.
- **Ticks are not time.** Latency in ticks maps to wall-clock latency only
  through an assumed tick duration, which this specification does not
  fix. Do not convert without stating the assumption.
- **End-of-run effects.** Volume still stored when the run ends has been
  neither delivered nor spilled. Short runs flatter storage policies;
  tick count is part of every result.

## 14. Non-goals

- Real hydrology, flood prediction, or civil engineering.
- A wire protocol, packet format, or interoperability standard.
- Production flow control, queueing, or stream-processing infrastructure.
- Any claim that the watershed policy beats the baseline in general. That
  is what the benchmark is for, scenario by scenario, including the
  scenarios where it loses.

## 15. References

- `CONTRACT.md` — binding implementation contract for this repository.
- `bench/bench.py` — the only sanctioned producer of benchmark results.
- `bin/watershed` — command-line entry point (Section 12).
