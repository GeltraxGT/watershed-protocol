"use strict";
/*
 * Watershed Protocol — qualitative in-browser simulation.
 * Mirrors the core rules in miniature: seeded rain over three headwaters,
 * confluence aggregation of same-tick events (volume preserved, count reduced),
 * a dam with capacity + max release per tick, a floodplain that absorbs bursts
 * and returns water slowly, travel delay, and spill that is counted, never
 * silently dropped. Direct policy = travel delay only. These numbers are
 * illustrative simulation output, not benchmark results from the Python core.
 */

var RAIN_TICKS = 90;
var MAX_TICKS = 180;
var STORM_START = 25;
var STORM_END = 45; // exclusive
var SOURCES = 3;
var DAM_CAPACITY = 210;
var DAM_MAX_RELEASE = 13;
var FLOODPLAIN_CAPACITY = 170;
var FLOODPLAIN_RETURN = 3;
var DIRECT_DELAY = 3;

/* Deterministic seeded RNG (mulberry32): same seed, same rain, both policies. */
function mulberry32(seed) {
  var a = seed >>> 0;
  return function () {
    a = (a + 0x6d2b79f5) >>> 0;
    var t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* Rain schedule depends only on scenario + seed, never on policy. */
function generateRain(scenario, seed) {
  var rng = mulberry32(seed);
  var rain = [];
  for (var tick = 0; tick < RAIN_TICKS; tick++) {
    var storming = scenario === "storm" && tick >= STORM_START && tick < STORM_END;
    var arrivals = [];
    for (var s = 0; s < SOURCES; s++) {
      var volume = storming ? 7 + rng() * 8 : 2 + rng() * 4;
      arrivals.push({ volume: volume, born: tick, count: 1, source: s });
    }
    rain.push(arrivals);
  }
  return rain;
}

function queueVolume(queue) {
  var total = 0;
  for (var i = 0; i < queue.length; i++) total += queue[i].volume;
  return total;
}

/* Move up to `amount` volume from the front of `from` into `to`,
   splitting parcels as needed and preserving their birth tick (for latency). */
function moveVolume(from, to, amount) {
  var moved = 0;
  while (amount > 1e-9 && from.length > 0) {
    var head = from[0];
    var take = Math.min(head.volume, amount);
    to.push({ volume: take, born: head.born, count: head.count * (take / head.volume) });
    head.volume -= take;
    moved += take;
    amount -= take;
    if (head.volume <= 1e-9) from.shift();
  }
  return moved;
}

function createRun(policy, scenario, seed) {
  return {
    policy: policy,
    scenario: scenario,
    seed: seed,
    rain: generateRain(scenario, seed),
    tick: 0,
    done: false,
    pipeline: [],      // direct policy: parcels in transit
    dam: [],           // watershed: parcels held behind the dam
    floodplain: [],    // watershed: parcels absorbed by the floodplain
    volumeIn: 0,
    volumeOut: 0,
    eventsOut: 0,
    peakOut: 0,
    latencyVolumeTicks: 0,
    aggregatedEvents: 0,
    spilledVolume: 0,
    lastInflowBySource: [0, 0, 0],
    lastOut: 0,
    lastSpill: 0,
    seriesOut: []
  };
}

function storedVolume(state) {
  return queueVolume(state.dam) + queueVolume(state.floodplain) +
    state.pipeline.reduce(function (sum, p) { return sum + p.parcel.volume; }, 0);
}

function stepRun(state) {
  if (state.done) return state;
  var tick = state.tick;
  var arrivals = tick < RAIN_TICKS ? state.rain[tick].map(function (p) {
    return { volume: p.volume, born: p.born, count: p.count, source: p.source };
  }) : [];
  state.lastInflowBySource = [0, 0, 0];
  arrivals.forEach(function (p) {
    state.lastInflowBySource[p.source] += p.volume;
    state.volumeIn += p.volume;
  });
  state.lastSpill = 0;
  var outflow = [];

  if (state.policy === "direct") {
    // No dams, no floodplain, no aggregation: travel delay only.
    arrivals.forEach(function (p) {
      state.pipeline.push({ releaseTick: tick + DIRECT_DELAY, parcel: p });
    });
  } else {
    // Floodplain returns water slowly to the dam when there is room.
    var damRoom = DAM_CAPACITY - queueVolume(state.dam);
    if (damRoom > 0) moveVolume(state.floodplain, state.dam, Math.min(FLOODPLAIN_RETURN, damRoom));

    if (arrivals.length > 0) {
      // Confluence aggregation: same-tick events merge into one aggregate,
      // preserving total volume and count metadata.
      var aggregate = {
        volume: arrivals.reduce(function (s, p) { return s + p.volume; }, 0),
        born: tick,
        count: arrivals.length
      };
      state.aggregatedEvents += arrivals.length - 1;
      var incoming = [aggregate];
      moveVolume(incoming, state.dam, DAM_CAPACITY - queueVolume(state.dam));
      if (incoming.length > 0) {
        // Dam full: the burst spills sideways into the floodplain.
        moveVolume(incoming, state.floodplain,
          FLOODPLAIN_CAPACITY - queueVolume(state.floodplain));
      }
      if (incoming.length > 0) {
        // Floodplain full too: overflow is counted, never silently dropped.
        state.lastSpill = queueVolume(incoming);
        state.spilledVolume += state.lastSpill;
      }
    }
    // Dam releases at most DAM_MAX_RELEASE volume per tick, oldest first,
    // then the released water still travels the main stem (same delay as
    // direct), so watershed latency is never dishonestly lower.
    var released = [];
    moveVolume(state.dam, released, DAM_MAX_RELEASE);
    released.forEach(function (p) {
      state.pipeline.push({ releaseTick: tick + DIRECT_DELAY, parcel: p });
    });
  }
  state.pipeline = state.pipeline.filter(function (entry) {
    if (entry.releaseTick <= tick) { outflow.push(entry.parcel); return false; }
    return true;
  });

  var outVolume = queueVolume(outflow);
  outflow.forEach(function (p) {
    state.latencyVolumeTicks += p.volume * (tick - p.born);
  });
  if (outVolume > 0) {
    state.eventsOut += state.policy === "direct" ? outflow.length : 1;
  }
  state.volumeOut += outVolume;
  state.lastOut = outVolume;
  state.peakOut = Math.max(state.peakOut, outVolume);
  state.seriesOut.push(outVolume);
  state.tick += 1;

  if ((state.tick >= RAIN_TICKS && storedVolume(state) <= 1e-9) ||
      state.tick >= MAX_TICKS) {
    state.done = true;
  }
  return state;
}

function runToEnd(state) {
  while (!state.done) stepRun(state);
  return state;
}

function summarise(state) {
  return {
    policy: state.policy,
    scenario: state.scenario,
    seed: state.seed,
    ticks: state.tick,
    volumeIn: state.volumeIn,
    volumeOut: state.volumeOut,
    storedVolume: storedVolume(state),
    spilledVolume: state.spilledVolume,
    aggregatedEvents: state.aggregatedEvents,
    eventsOut: state.eventsOut,
    peakOut: state.peakOut,
    meanLatency: state.volumeOut > 0 ? state.latencyVolumeTicks / state.volumeOut : 0,
    damFraction: queueVolume(state.dam) / DAM_CAPACITY,
    floodplainFraction: queueVolume(state.floodplain) / FLOODPLAIN_CAPACITY
  };
}

var api = {
  createRun: createRun,
  stepRun: stepRun,
  runToEnd: runToEnd,
  summarise: summarise,
  generateRain: generateRain,
  constants: {
    RAIN_TICKS: RAIN_TICKS, DAM_CAPACITY: DAM_CAPACITY,
    DAM_MAX_RELEASE: DAM_MAX_RELEASE, FLOODPLAIN_CAPACITY: FLOODPLAIN_CAPACITY
  }
};
if (typeof window !== "undefined") window.WatershedSim = api;
if (typeof module !== "undefined" && module.exports) module.exports = api;

/* ---------------- browser UI (skipped when loaded headless in Node) ---------------- */
if (typeof document !== "undefined") {
  var $ = function (id) { return document.getElementById(id); };
  var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var state = null;
  var timer = null;
  var completed = {}; // "scenario:seed:policy" -> summary, for the comparison verdict

  function currentPolicy() {
    var checked = document.querySelector('input[name="policy"]:checked');
    return checked ? checked.value : "watershed";
  }
  function currentSeed() {
    var value = parseInt($("seed").value, 10);
    return isNaN(value) ? 42 : Math.max(0, value);
  }
  function fmt(n) { return Math.round(n).toLocaleString("en-US"); }

  function statusText(s) {
    var summary = summarise(s);
    var damPct = Math.round(summary.damFraction * 100);
    var floodPct = Math.round(summary.floodplainFraction * 100);
    if (s.done) {
      return "Status: ✓ complete — downstream peak " + fmt(s.peakOut) +
        " volume units in one tick, mean latency " + summary.meanLatency.toFixed(1) +
        " ticks, spilled " + fmt(s.spilledVolume) + " (counted, not dropped).";
    }
    if (s.policy === "direct") {
      return "Status: ● direct flow — nothing held back, burst travels straight " +
        "downstream after a " + DIRECT_DELAY + "-tick delay. Out this tick: " +
        fmt(s.lastOut) + " volume units.";
    }
    if (s.lastSpill > 0) {
      return "Status: ▲ spilling — dam " + damPct + "% full and floodplain " +
        floodPct + "% used, so " + fmt(s.lastSpill) +
        " volume units spilled this tick (counted in the counters).";
    }
    if (s.tick >= RAIN_TICKS) {
      return "Status: ● draining — rain has stopped, dam " + damPct +
        "% full, floodplain " + floodPct + "% used, releasing up to " +
        DAM_MAX_RELEASE + " volume units per tick.";
    }
    var storming = s.scenario === "storm" && s.tick >= STORM_START && s.tick < STORM_END;
    return "Status: ● " + (storming ? "storm over the headwaters, holding the flood" : "holding") +
      " — dam " + damPct + "% full, floodplain " + floodPct + "% used, " +
      "releasing " + fmt(s.lastOut) + " volume units this tick.";
  }

  function render() {
    var s = state;
    var summary = summarise(s);
    $("status").textContent = statusText(s);
    $("c-peak").textContent = fmt(s.peakOut) + " volume units in one tick";
    $("c-latency").textContent = summary.meanLatency.toFixed(1) + " ticks";
    $("c-volume").textContent = fmt(s.volumeIn) + " in, " + fmt(s.volumeOut) + " out";
    $("c-stored").textContent = fmt(summary.storedVolume) + " volume units";
    $("c-agg").textContent = fmt(s.aggregatedEvents) + " events";
    $("c-spill").textContent = fmt(s.spilledVolume) + " volume units";
    $("c-tick").textContent = s.tick + (s.done ? " (finished)" : " so far");
    $("c-policy").textContent = s.policy;
    $("c-scenario").textContent = s.scenario === "storm" ? "storm" : "steady rain";
    $("c-seed").textContent = String(s.seed);

    var direct = s.policy === "direct";
    var damH = 116 * summary.damFraction;
    $("dam-water").setAttribute("height", damH.toFixed(1));
    $("dam-water").setAttribute("y", (230 - damH).toFixed(1));
    var floodH = 48 * summary.floodplainFraction;
    $("flood-water").setAttribute("height", floodH.toFixed(1));
    $("flood-water").setAttribute("y", (322 - floodH).toFixed(1));
    $("dam-label").textContent = direct ? "dam bypassed (direct)"
      : "dam " + Math.round(summary.damFraction * 100) + "% full";
    $("flood-label").textContent = direct ? "floodplain bypassed (direct)"
      : "floodplain " + Math.round(summary.floodplainFraction * 100) + "% used";
    $("agg-label").textContent = direct ? "no aggregation (direct)"
      : "aggregates same-tick events";
    $("out-label").textContent = "out: " + fmt(s.lastOut) + " / tick";
    $("rain").hidden = !(s.tick < RAIN_TICKS && !s.done);
    ["trib-a", "trib-b", "trib-c"].forEach(function (id, i) {
      var w = Math.min(12, 2 + s.lastInflowBySource[i] * 0.55);
      $(id).style.strokeWidth = w.toFixed(1);
    });
    $("stem-out").style.strokeWidth = Math.min(16, 3 + s.lastOut * 0.3).toFixed(1);

    var scale = Math.max(50, s.peakOut);
    var bars = "";
    s.seriesOut.forEach(function (v, i) {
      var h = (v / scale) * 100;
      bars += '<rect x="' + (i * 4.5).toFixed(1) + '" y="' + (110 - h).toFixed(1) +
        '" width="3.5" height="' + h.toFixed(1) + '"></rect>';
    });
    $("bars").innerHTML = bars;
  }

  function verdict() {
    var s = state;
    var otherPolicy = s.policy === "direct" ? "watershed" : "direct";
    var mine = completed[s.scenario + ":" + s.seed + ":" + s.policy];
    var other = completed[s.scenario + ":" + s.seed + ":" + otherPolicy];
    if (mine && other) {
      var direct = s.policy === "direct" ? mine : other;
      var watershed = s.policy === "direct" ? other : mine;
      $("verdict").textContent =
        "Same seeded rain, both policies: direct peaked at " + fmt(direct.peakOut) +
        " volume units in one tick with mean latency " + direct.meanLatency.toFixed(1) +
        " ticks; watershed peaked at " + fmt(watershed.peakOut) +
        " with mean latency " + watershed.meanLatency.toFixed(1) + " ticks and " +
        fmt(watershed.spilledVolume) + " spilled (counted). Lower peak, paid for in waiting time.";
    } else if (s.done) {
      $("verdict").textContent = "Now flip the policy toggle: the exact same seeded rain " +
        "(seed " + s.seed + ") replays under " + otherPolicy + " for a fair comparison.";
    } else {
      $("verdict").textContent = "";
    }
  }

  function stopTimer() {
    if (timer !== null) { clearInterval(timer); timer = null; }
    $("pause").textContent = "Resume";
    $("pause").setAttribute("aria-pressed", "true");
  }
  function startTimer() {
    if (state.done) return;
    stopTimerSilent();
    timer = setInterval(function () {
      stepRun(state);
      render();
      if (state.done) { finish(); }
    }, 55);
    $("pause").textContent = "Pause";
    $("pause").setAttribute("aria-pressed", "false");
  }
  function stopTimerSilent() {
    if (timer !== null) { clearInterval(timer); timer = null; }
  }
  function finish() {
    stopTimerSilent();
    $("pause").textContent = "Pause";
    $("pause").setAttribute("aria-pressed", "false");
    completed[state.scenario + ":" + state.seed + ":" + state.policy] = summarise(state);
    render();
    verdict();
  }

  function start(scenario, autoplay) {
    stopTimerSilent();
    state = createRun(currentPolicy(), scenario, currentSeed());
    render();
    verdict();
    if (!autoplay) {
      $("status").textContent = "Status: ready — press “Run storm” or “Step one tick”.";
      return;
    }
    if (reducedMotion) {
      // Reduced motion: no animation, jump straight to the finished result.
      runToEnd(state);
      finish();
      $("status").textContent += " (Reduced-motion preference honoured: shown finished, no animation.)";
      return;
    }
    startTimer();
  }

  $("storm").addEventListener("click", function () { start("storm", true); });
  $("steady").addEventListener("click", function () { start("steady", true); });
  $("reset").addEventListener("click", function () { start(state.scenario, false); });
  $("step").addEventListener("click", function () {
    stopTimer();
    if (!state.done) { stepRun(state); render(); if (state.done) finish(); }
  });
  $("pause").addEventListener("click", function () {
    if (timer !== null) { stopTimer(); }
    else if (!state.done) {
      if (reducedMotion) { runToEnd(state); finish(); }
      else { startTimer(); }
    }
  });
  document.querySelectorAll('input[name="policy"]').forEach(function (radio) {
    radio.addEventListener("change", function () { start(state.scenario, true); });
  });
  $("seed").addEventListener("change", function () { start(state.scenario, true); });

  // Loading state ends here; auto-run the storm unless reduced motion is preferred.
  $("loading").hidden = true;
  start("storm", !reducedMotion);
  if (reducedMotion) {
    $("status").textContent = "Status: ready — reduced-motion preference honoured, " +
      "so nothing animates on its own. Press “Run storm” for the finished result " +
      "or “Step one tick” to walk through it.";
  }
}
