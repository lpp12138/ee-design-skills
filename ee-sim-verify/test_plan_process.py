import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parent
POWER = ROOT.parent/"ee-power-emi/assets"


class PlanProcessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cmd = [sys.executable,ROOT/"scripts/project.py","plan.json","--out","board","--progress"]

    def test_progress_and_replay(self):
        checks = [dict(id="坏数据",tool="loop",args=["absent.csv"]),
                  dict(id="loop",tool="loop",args=[str(POWER/"loop.csv"),"--min-pm-deg","20"]),
                  dict(id="rail",tool="rail",args=[str(POWER/"rail.csv"),"--target-v","3.3"])]
        (self.tmp/"plan.json").write_text(json.dumps(dict(checks=checks)))
        reports = []
        for jobs in [1,3]:
            proc = subprocess.run([*self.cmd,"-j",str(jobs)],cwd=self.tmp,capture_output=True,text=True)
            self.assertEqual(proc.returncode,2,proc.stderr)
            report = json.loads((self.tmp/"board.json").read_text())
            reports.append(report["results"])
            events = [json.loads(line) for line in proc.stderr.splitlines()]
            self.assertEqual(json.loads(proc.stdout),report["counts"])
            self.assertEqual(len(events),6)
            self.assertEqual(events[-1]["completed"],3)
            for row in report["results"]:
                self.assertEqual([e["state"] for e in events if e["id"]==row["spec"]["id"]],
                                 ["started",row["status"]])
        self.assertEqual(*reports)

    @unittest.skipUnless(os.name=="posix","POSIX process group termination")
    def test_cancel_running_simulators_preserves_reports(self):
        fake = self.tmp/"ngspice"
        fake.write_text("""#!/usr/bin/env python3
import os,signal,time
from pathlib import Path
root = Path(os.environ["MARKERS"])
def stop(*args):
    (root/str(os.getpid())).write_text("stopped")
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
(root/str(os.getpid())).write_text("started")
time.sleep(20)
""")
        fake.chmod(0o755)
        tmp = self.tmp/"scratch"
        markers = self.tmp/"markers"
        tmp.mkdir()
        markers.mkdir()
        checks = [dict(id=str(i),tool="loop",args=["case.cir"]) for i in range(5)]
        (self.tmp/"plan.json").write_text(json.dumps(dict(checks=checks)))
        for ext in ("md","json"):
            (self.tmp/("board."+ext)).write_text("old")
        env = dict(os.environ,PATH=str(self.tmp)+os.pathsep+os.environ["PATH"],
                   MARKERS=str(markers),TMPDIR=str(tmp))
        with subprocess.Popen([*self.cmd,"-j","2"],cwd=self.tmp,env=env,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) as proc:
            deadline = time.monotonic()+8
            while time.monotonic()<deadline and proc.poll() is None:
                files = list(markers.iterdir())
                if len(files)==2 and all(f.read_text()=="started" for f in files):
                    break
                time.sleep(.02)
            proc.send_signal(signal.SIGINT)
            out,log = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode,130,log)
        self.assertEqual(out,"")
        self.assertNotIn("Traceback",log)
        self.assertEqual([f.read_text() for f in markers.iterdir()],["stopped","stopped"])
        self.assertEqual(list(tmp.iterdir()),[])
        for ext in ("md","json"):
            self.assertEqual((self.tmp/("board."+ext)).read_text(),"old")
