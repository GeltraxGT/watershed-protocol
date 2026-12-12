"""Slice C demo tests: self-contained page, honest labels, accessible controls,
and (when Node is available) the qualitative simulation rules themselves."""
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "web" / "watershed.js").read_text(encoding="utf-8")
CSS = (ROOT / "web" / "style.css").read_text(encoding="utf-8")


class DemoFiles(unittest.TestCase):
    def test_files_exist(self):
        for name in ("web/index.html", "web/watershed.js", "web/style.css"):
            self.assertTrue((ROOT / name).is_file(), name)

    def test_root_redirects_to_web(self):
        root = (ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("url=web/", root)

    def test_zero_external_resources(self):
        for label, text in (("html", HTML), ("js", JS), ("css", CSS)):
            self.assertNotRegex(text, r"https?://", label)
            self.assertNotRegex(text, r'(?:src|href)\s*=\s*["\']//', label)
            self.assertNotIn("@import", text, label)
            self.assertNotRegex(text, r"url\(\s*['\"]?(?!#)", label)
        # Only local relative assets are referenced.
        refs = re.findall(r'(?:src|href)="([^"]+)"', HTML)
        # Local assets plus an inline empty favicon (no external request).
        self.assertEqual(sorted(refs), ["data:,", "style.css", "watershed.js"])


class DemoContent(unittest.TestCase):
    def test_honest_simulation_label(self):
        self.assertIn("in-browser simulation", HTML)
        self.assertIn("not benchmark results", HTML)
        self.assertIn("qualitative", HTML)

    def test_map_elements(self):
        for marker in ("tributar", "confluence", "dam", "floodplain",
                       "headwaters", "downstream outlet"):
            self.assertIn(marker, HTML.lower(), marker)
        for element_id in ("trib-a", "trib-b", "trib-c", "dam-water",
                           "flood-water", "dam-label", "flood-label"):
            self.assertIn(f'id="{element_id}"', HTML, element_id)

    def test_controls(self):
        self.assertIn('id="storm"', HTML)
        self.assertIn("Run storm", HTML)
        self.assertIn('name="policy"', HTML)
        self.assertIn('value="direct"', HTML)
        self.assertIn('value="watershed"', HTML)
        self.assertIn("same seeded rain", HTML.lower())
        self.assertIn('id="seed"', HTML)

    def test_counters_in_words(self):
        for marker in ("Downstream peak", "Mean latency", "Spilled volume",
                       "merged away", "never silently dropped"):
            self.assertIn(marker, HTML, marker)

    def test_loading_state_and_noscript(self):
        self.assertIn('id="loading"', HTML)
        self.assertIn("Loading simulation", HTML)
        self.assertIn("<noscript>", HTML)
        self.assertIn('$("loading").hidden = true', JS)

    def test_keyboard_and_reduced_motion(self):
        # Native buttons/radios are keyboard-operable; focus is visible.
        self.assertGreaterEqual(HTML.count("<button"), 4)
        self.assertIn(":focus-visible", CSS)
        self.assertIn("prefers-reduced-motion", CSS)
        self.assertIn("prefers-reduced-motion", JS)
        self.assertIn("Keyboard:", HTML)

    def test_status_not_colour_alone(self):
        self.assertIn('aria-live="polite"', HTML)
        self.assertIn('role="status"', HTML)
        # Percentages and words are written into the labels, not just fills.
        self.assertIn("% full", JS)
        self.assertIn("% used", JS)
        self.assertIn("spilling", JS)
        self.assertIn("bypassed (direct)", JS)


class SimulationRules(unittest.TestCase):
    def test_js_mirrors_core_rules(self):
        for marker in ("mulberry32", "generateRain", "aggregation",
                       "DAM_CAPACITY", "DAM_MAX_RELEASE",
                       "FLOODPLAIN_CAPACITY", "spilledVolume",
                       "never silently dropped", "DIRECT_DELAY"):
            self.assertIn(marker, JS, marker)

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_simulation_behaviour_in_node(self):
        script = """
const sim = require(process.argv[1]);
const run = (p, s, seed) => sim.summarise(sim.runToEnd(sim.createRun(p, s, seed)));
const direct = run("direct", "storm", 42);
const shed = run("watershed", "storm", 42);
// Same seeded rain for both policies.
if (Math.abs(direct.volumeIn - shed.volumeIn) > 1e-9) throw new Error("rain differs");
// Watershed cuts the downstream peak, pays in latency.
if (!(shed.peakOut < direct.peakOut)) throw new Error("peak not cut");
if (!(shed.meanLatency > direct.meanLatency)) throw new Error("latency not paid");
// Aggregation merges events; spill is counted; conservation holds.
if (!(shed.aggregatedEvents > 0)) throw new Error("no aggregation");
if (!(shed.spilledVolume > 0)) throw new Error("spill not counted");
for (const r of [direct, shed]) {
  const err = r.volumeIn - r.volumeOut - r.storedVolume - r.spilledVolume;
  if (Math.abs(err) > 1e-6) throw new Error("conservation broken: " + err);
}
// Deterministic per seed.
const again = run("watershed", "storm", 42);
if (JSON.stringify(again) !== JSON.stringify(shed)) throw new Error("not deterministic");
console.log("ok");
"""
        result = subprocess.run(
            ["node", "-e", script, str(ROOT / "web" / "watershed.js")],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
