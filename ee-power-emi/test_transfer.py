import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent


class TransferTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.spec = json.loads((ROOT/"assets/transfer.json").read_text())

    def solve(self,*args,code=0):
        spec = self.tmp/"spec.json"
        spec.write_text(json.dumps(self.spec))
        proc = subprocess.run(["uv","run",ROOT/"scripts/transfer.py",spec,"--trace",*args],
                              cwd=self.tmp,text=True,capture_output=True)
        self.assertEqual(proc.returncode,code,proc.stderr or proc.stdout[:300])
        self.assertNotIn("Traceback",proc.stderr)
        if code!=2:
            return json.loads(proc.stdout)

    def test_phases(self):
        a = self.solve()
        b = self.solve("--independent",code=1)
        self.assertEqual(a["ports"],b["ports"])
        adc = a["ports"]["adc"]
        self.assertAlmostEqual(adc["peak_mv"],7.212993513)
        self.assertAlmostEqual(adc["bound_mv"],11.234465659)
        self.assertEqual(adc["peak_hz"],1.2e6)
        self.assertEqual(adc["bound_hz"],1e6)
        for name,path in adc["paths"].items():
            self.spec["ports"][name]["phase_deg"] = path["aligning_phase_deg"]
        aligned = self.solve(code=1)
        self.assertAlmostEqual(aligned["ports"]["adc"]["peak_mv"],adc["bound_mv"])

    def test_spice_basis_and_simultaneous_draw(self):
        subprocess.check_output(["ngspice","-n","-b",ROOT/"assets/transfer.cir"],cwd=self.tmp)
        data = self.solve()
        for name in ("cpu","adc","combined"):
            lines = (self.tmp/(name+".dat")).read_text().splitlines()
            for line,point in zip(lines,data["points"],strict=True):
                hz,*values = map(float,line.split())
                self.assertAlmostEqual(hz,point["hz"])
                for port,x,y in zip(("cpu","adc"),values[::2],values[1::2]):
                    wave = point["voltage_mv"][port] if name=="combined" else point["z_mohm"][port][name]
                    self.assertAlmostEqual(wave["real"],x*1000)
                    self.assertAlmostEqual(wave["imag"],y*1000)

    def test_resistive_shared_return(self):
        self.spec["branches"] = [
            dict(pins=["0","g"],r_mohm=3),
            dict(pins=["0","cpu_v"],r_mohm=2),
            dict(pins=["0","adc_v"],r_mohm=4)]
        for port in self.spec["ports"].values():
            port["pins"][1]="g"
        self.spec["ports"]["adc"]["peak_a"]=0
        d = self.solve()["points"][0]
        self.assertAlmostEqual(d["z_mohm"]["adc"]["cpu"]["real"],3)
        self.assertAlmostEqual(d["z_mohm"]["adc"]["adc"]["real"],7)
        self.assertAlmostEqual(d["voltage_mv"]["adc"]["real"],-1.8)

    def test_two_port_with_reversed_order(self):
        # 50 ohm reference, Z = [[.007,.003],[.003,.005]] ohm, S = I - 100*(Z+50I)^-1
        a,b,d = 50.007,.003,50.005
        det = a*d-b*b
        row = " ".join(f"{v} 0" for v in [1-100*d/det,100*b/det,100*b/det,1-100*a/det])
        path = self.tmp/"measured.s2p"
        path.write_text(f"# MHz S RI R 50\n0.1 {row}\n20 {row}\n")
        data = self.solve("--network",path,"--order","adc","cpu")
        z = data["points"][0]["z_mohm"]
        self.assertAlmostEqual(z["cpu"]["cpu"]["real"],5)
        self.assertAlmostEqual(z["adc"]["cpu"]["real"],3)
        self.assertAlmostEqual(z["adc"]["adc"]["real"],7)
        self.solve("--network",path,"--order","adc","adc",code=2)

    def test_invalid_graph(self):
        self.spec["branches"].append(dict(pins=["x","y"],r_mohm=10))
        self.solve(code=2)
        self.spec["branches"].pop()
        self.spec["ports"]["cpu"]["phase_deg"]=math.inf
        self.solve(code=2)
        self.spec["ports"]["cpu"]["phase_deg"]=0
        self.spec["ports"]["adc"]["pins"]=["adc_v","adc_v"]
        self.solve(code=2)

    def test_spice_touchstone_reconstruction(self):
        path = self.tmp/"generated.s2p"
        path.write_bytes(subprocess.check_output([sys.executable,ROOT/"scripts/transfer_fixture.py"],cwd=self.tmp))
        from_file = self.solve("--network",path,"--order","cpu","adc")
        model = self.solve()
        for x,y in zip(model["points"],from_file["points"],strict=True):
            for obs in ("cpu","adc"):
                for src in ("cpu","adc"):
                    for key in ("real","imag"):
                        self.assertAlmostEqual(x["z_mohm"][obs][src][key],y["z_mohm"][obs][src][key],delta=1e-8)
