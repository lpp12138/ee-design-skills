import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"


class PanelPlotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cfg = self.folder / "model.json"
        self.board = self.folder / "board.kicad_pcb"
        self.svg = self.folder / "reports" / "layout" / "panel.svg"
        self.cfg.write_bytes((ASSETS / "weave-panel.json").read_bytes())
        self.board.write_bytes((ASSETS / "weave.kicad_pcb").read_bytes())

    def export(self, expected, *, kicad=False, dest=None):
        inputs = {p: p.read_bytes() for p in (self.cfg, self.board)}
        cmd = (["uv", "run", ROOT / "scripts/kicad_weave.py", self.board] if kicad
               else [sys.executable, ROOT / "scripts/weave.py"])
        proc = subprocess.run([*cmd, self.cfg, "--svg", dest or self.svg], cwd=self.folder,
                              capture_output=True, text=True)
        for path, original in inputs.items():
            self.assertEqual(path.read_bytes(), original)
        self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback", proc.stderr)
        if expected == 2:
            self.assertNotIn("unrecognized arguments", proc.stderr)
            return
        svg = ET.parse(self.svg).getroot()
        self.assertEqual(svg.tag, "{http://www.w3.org/2000/svg}svg")
        statuses = [el.get("data-status") for el in svg.iter() if "data-status" in el.attrib]
        return json.loads(proc.stdout), statuses, "".join(svg.itertext())

    def write_pair(self, **options):
        model = dict(installed_deg=45, candidate_deg=[0], limit_ps=1, reserve_ps=.1,
                     cases={"glass": dict(pitch_mm=[1, 1], amplitude_ps_mm=[0, .1],
                                          base_ps_mm=6, axis_deg=0)},
                     pairs={"P<&N": dict(positive_mm=[[0, 0], [20, 0]],
                                         negative_mm=[[0, .5], [20, .5]])})
        self.cfg.write_text(json.dumps(dict(model, **options)))

    def test_kicad_panel(self):
        report, statuses, labels = self.export(1, kicad=True)
        self.assertEqual(report["recommendation_deg"], 15)
        self.assertIn("15", labels)
        for name in report["pairs"]:
            self.assertIn(name, labels)
        self.assertIn("over", statuses)
        self.assertIn("within", statuses)
        self.assertGreaterEqual(len(statuses), len(report["pairs"])*len(report["candidates"]))

    def test_polyline_escaped_label(self):
        self.write_pair()
        report, statuses, labels = self.export(0)
        self.assertEqual(report["recommendation_deg"], 45)
        self.assertIn("P<&N", labels)
        self.assertIn("within", statuses)
        self.assertIn("over", statuses)

    def test_unresolved(self):
        self.write_pair(angle_tolerance_deg=2, angle_max_samples=3)
        report, statuses, _ = self.export(3)
        self.assertIsNone(report["recommendation_deg"])
        self.assertIn("unconfirmed", statuses)

    def test_output_cannot_replace_inputs(self):
        for path in (self.cfg, self.board):
            self.export(2, kicad=True, dest=path)
        self.write_pair()
        self.export(2, dest=self.cfg)
