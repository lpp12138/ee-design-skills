"""Predict narrowband differential-mode insertion loss at measured terminations."""
import argparse
import cmath
import csv
import json
import math
from pathlib import Path

from prescan import number


def quantity(x,zero=False):
    x = number(x)
    if x<0 or (not zero and x==0):
        raise ValueError("Use positive components and nonnegative parasitics")
    return x


def shunt(branches,s):
    y = 0j
    for branch in branches:
        c = quantity(branch["uf"])*1e-6
        r = quantity(branch["esr_mohm"],True)*1e-3
        l = quantity(branch["esl_nh"],True)*1e-9
        y += 1/(r+s*l+1/(s*c))
    return y


def model(case,hz):
    s = 2j*math.pi*hz
    coil = case["inductor"]
    zl = quantity(coil["dcr_mohm"],True)*1e-3+s*quantity(coil["uh"],True)*1e-6
    series = zl/(1+s*quantity(coil["parallel_pf"],True)*1e-12*zl)
    y1 = shunt(case["converter_side"],s)
    y2 = shunt(case["lisn_side"],s)
    # Cascade from noise source to receiver: shunt, series, shunt.
    return 1+series*y2,series,y1+y2+y1*series*y2,1+series*y1


def relative(abcd,zin,lisn):
    a,b,c,d = abcd
    den = a*lisn+b+zin*(c*lisn+d)
    return (zin+lisn)/den


def sweep(path):
    data = []
    with path.open(encoding="utf-8-sig",newline="") as stream:
        for row in csv.DictReader(stream):
            hz = quantity(row["hz"])
            if data and hz<=data[-1][0]:
                raise ValueError("Frequencies must increase strictly")
            zin,lisn = (complex(number(row[k+"_re"]),number(row[k+"_im"])) for k in ("zin","lisn"))
            if not zin or not lisn or not zin+lisn:
                raise ValueError(f"Undefined baseline termination at {hz} Hz")
            limit = number(row["limit_dbuv"]) if row["limit_dbuv"].strip() else None
            data.append((hz,zin,lisn,number(row["baseline_dbuv"]),limit))
    if not data:
        raise ValueError("Empty baseline sweep")
    return data


def evaluate(case,data,reserve):
    rows = []
    for hz,zin,lisn,level,limit in data:
        try:
            abcd = model(case,hz)
            ratio = relative(abcd,zin,lisn)
            il = -20*math.log10(abs(ratio))
            matched = -20*math.log10(abs(relative(abcd,50,50)))
        except (ZeroDivisionError, OverflowError) as exc:
            raise ValueError(f"Singular network at {hz} Hz") from exc
        filtered = level-il
        rows.append(dict(hz=hz,baseline_dbuv=level,filtered_dbuv=filtered,limit_dbuv=limit,
                         insertion_db=il,matched_db=matched,phase_deg=math.degrees(cmath.phase(ratio)),
                         margin_db=None if limit is None else limit-reserve-filtered))
    rated = [r for r in rows if r["margin_db"] is not None]
    worst = min(rated,key=lambda r:r["margin_db"],default=None)
    return dict(worst=worst,minimum_loss=min(rows,key=lambda r:r["insertion_db"]),
                largest_mismatch=max(rows,key=lambda r:abs(r["matched_db"]-r["insertion_db"])),
                amplified=sum(r["insertion_db"]<0 for r in rows),
                violations=sum(r["margin_db"]<0 for r in rated),rows=rows)


def export_impedance(path,cases,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["hz","zin_re","zin_im",*(name+suffix for name in cases for suffix in ("_re","_im"))])
        for hz,zin,lisn,_,_ in data:
            row = [hz,zin.real,zin.imag]
            for case in cases.values():
                a,b,c,d = model(case,hz)
                z = (a*lisn+b)/(c*lisn+d)
                row.extend((z.real,z.imag))
            writer.writerow(row)


def analyze(path,export=None,impedance=None):
    cfg = json.loads(path.read_text())
    reserve = quantity(cfg["reserve_db"],True)
    data = sweep(path.parent/cfg["trace"])
    cases = {name:evaluate(case,data,reserve) for name,case in cfg["cases"].items()}
    if not cases:
        raise ValueError("Specify at least one filter")
    if impedance:
        if "zin" in cases:
            raise ValueError("Reserve zin for converter impedance")
        export_impedance(impedance,cfg["cases"],data)
    if export:
        export.parent.mkdir(parents=True,exist_ok=True)
        with export.open("w",newline="") as f:
            writer = csv.DictWriter(f,fieldnames=["case",*next(iter(cases.values()))["rows"][0]])
            writer.writeheader()
            for name,case in cases.items():
                writer.writerows(dict(case=name,**row) for row in case["rows"])
    for case in cases.values():
        del case["rows"]
    missing = [hz for hz,*_,limit in data if limit is None]
    installed = cfg["installed"]
    current = cases[installed]
    feasible = [name for name,c in cases.items() if not missing and not c["violations"]]
    best = max(feasible,key=lambda k:cases[k]["worst"]["margin_db"],default=None)
    return dict(installed=installed,cases=cases,feasible=feasible,recommended=best,
                frequency_hz=[r[0] for r in data], samples=len(data),reserve_db=reserve,unrated_hz=missing,incomplete=bool(missing),
                sampled_status="over" if current["violations"] else "partial" if missing else "within")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("config",type=Path)
    p.add_argument("--export",type=Path,help="Write all per-frequency predictions to CSV")
    p.add_argument("--impedance",type=Path,help="Write source impedances for interaction.py")
    args = p.parse_args()
    try:
        report = analyze(args.config,args.export,args.impedance)
        print(json.dumps(report,indent=2,allow_nan=False))
    except (OSError,ValueError,TypeError,ArithmeticError,KeyError,AttributeError,csv.Error) as exc:
        p.error(str(exc))
    raise SystemExit({"within":0,"over":1,"partial":2}[report["sampled_status"]])
