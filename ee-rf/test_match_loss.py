import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT/"assets"


class MatchLossTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.cfg = json.loads((ASSETS/"match-loss.json").read_text())
        self.cfg["load"] = str(ASSETS/"load.s1p")

    def solve(self,code,*args):
        (self.tmp/"cfg.json").write_text(json.dumps(self.cfg))
        p = subprocess.run(["uv","run",ROOT/"scripts/match_loss.py","cfg.json",*args],
                           cwd=self.tmp,capture_output=True,text=True)
        self.assertEqual(p.returncode,code,p.stderr or p.stdout[-300:])
        self.assertNotIn("Traceback",p.stderr)
        if code!=2:
            return json.loads(p.stdout)

    def test_sweep(self):
        d = self.solve(1)
        self.assertEqual(d["recommended"],"alternate")
        self.assertGreater(d["installed"]["worst_return"]["rl_db"],16)
        self.assertEqual(d["installed"]["worst_delivery"]["failed"],["delivered"])
        self.assertEqual(len(d["candidates"]["two_parts"]["points"]),27)
        for candidate in d["candidates"].values():
            self.assertLess(candidate["max_balance_error"],1e-12)
        self.cfg["installed"]="alternate"
        self.assertAlmostEqual(self.solve(0)["installed"]["worst_delivery"]["delivered_pct"],96.851495707)

    def test_ac_power_split(self):
        subprocess.run(["ngspice","-n","-b",ASSETS/"match-loss.cir"],cwd=self.tmp,check=True,capture_output=True)
        hz,load,coil,cap,reflected = map(float,(self.tmp/"match.dat").read_text().split())
        points = self.solve(1)["candidates"]["two_parts"]["points"]
        p = next(x for x in points if x["values"]==[3.3,10] and x["hz"]==hz)
        for got,expected in zip([p["delivered_pct"],*p["component_pct"],p["reflected_pct"]],
                                [load,coil,cap,reflected]):
            self.assertAlmostEqual(got,expected*100,places=7)

    def test_ideal_equivalence(self):
        values = {"SL":2.1,"PL":3.3,"SC":8.2,"PC":1.1}
        self.cfg["candidates"]["compact"]=[dict(kind=k,value=v,esr_ohm=0,tolerance_pct=0)
                                          for k,v in values.items()]
        reference = json.loads(subprocess.check_output(["uv","run",ROOT/"scripts/match.py",
            ASSETS/"load.s1p","--candidate",",".join(f"{k}:{v}" for k,v in values.items())]))
        self.cfg.update(min_rl_db=0,min_delivered_pct=0)
        for row,db in zip(self.solve(0)["installed"]["points"],reference["candidates"][0]["s11_db"]):
            self.assertAlmostEqual(row["rl_db"],-db)
            self.assertEqual(row["dissipated_pct"],0)

    def test_reactance_and_override(self):
        self.cfg.update(min_rl_db=0,min_delivered_pct=0)
        self.cfg["candidates"]["compact"][0]["parallel_pf"]=4
        self.assertEqual(self.solve(1)["installed"]["points"][0]["reactance_changed"],[0])
        self.cfg["require_reactance"]=False
        (self.tmp/"port.s1p").write_text("# MHz S RI R 50\n2400 1 0\n2500 -1 0\n")
        d=self.solve(0,"--load","port.s1p")
        self.assertEqual(d["installed"]["worst_delivery"]["delivered_pct"],0)
        self.assertEqual(d["frequency_hz"],[2.4e9,2.5e9])

    def test_bad_config(self):
        for key,value in (("tolerance_pct",100),("esr_ohm",-1),("kind","X")):
            part=self.cfg["candidates"]["compact"][0]
            saved=part[key]
            part[key]=value
            self.solve(2)
            part[key]=saved
