"""Check recorded frequency exports against ordered retest batches without instrument access."""
import argparse
import csv
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path

from segments import FIELDS, GROUP


def frequency(raw):
    value = Decimal(raw)
    if (not value.is_finite() or value<0 or len(value.as_tuple().digits)>32 or
            not -40<=value.as_tuple().exponent<=40):
        raise ValueError("Invalid frequency or tolerance")
    return value


def rows(path, required, optional=()):
    with path.open(encoding="utf-8-sig",newline="") as stream:
        reader = csv.DictReader(stream,strict=True)
        cols = reader.fieldnames or []
        if len(cols)!=len(set(cols)) or not set(required)<=set(cols)<=set(required)|set(optional):
            raise ValueError(f"Check columns in {path}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Malformed row at line {reader.line_num}")
            yield reader.line_num,row


def read_plan(path):
    batches = {}
    seen = {}
    total = 0
    for line,row in rows(path,FIELDS):
        batch,segment,n = (int(row[k]) for k in ("batch","segment","points"))
        group = tuple(row[k] for k in GROUP)
        if batch not in (len(batches),len(batches)+1) or batch<1 or n<1:
            raise ValueError(f"Invalid batch or point count at line {line}")
        item = batches.setdefault(batch,dict(group=group,segments=0,points=[]))
        if item["group"]!=group or segment!=item["segments"]+1:
            raise ValueError(f"Mixed group or segment sequence at line {line}")
        start,stop,step = (frequency(row[k]) for k in ("start_hz","stop_hz","step_hz"))
        if (start+step*(n-1)!=stop or (n==1)!=(step==0)
                or row["mode"]!=("spot" if n==1 else "linear")
                or (group in seen and seen[group]>=start)):
            raise ValueError(f"Inconsistent or overlapping segment at line {line}")
        total += n
        if total>1000000:
            raise ValueError("Split plans larger than one million points")
        item["segments"] += 1
        item["points"].extend((start+step*i,segment) for i in range(n))
        seen[group] = stop
    return batches


def audit(plan,capture,tol,accepted=None):
    batches = read_plan(plan)
    issues,missing,records = [],[],{}
    for line,row in rows(capture,("batch","hz"),("segment","report","stage","source_path","check_id")):
        batch = int(row["batch"])
        hz = frequency(row["hz"])
        seg = int(row["segment"]) if "segment" in row else None
        record = dict(batch=batch,hz=hz,line=line)
        if batch not in batches:
            issues.append(dict(record,reason="unknown_batch"))
            continue
        identity = dict(zip(GROUP,batches[batch]["group"]))
        if any(row[k]!=v for k,v in identity.items() if k in row):
            issues.append(dict(record,reason="wrong_source"))
            continue
        if seg is not None and not 1<=seg<=batches[batch]["segments"]:
            issues.append(dict(record,reason="unknown_segment",segment=seg))
            continue
        values = records.setdefault(batch,[])
        if values and hz<values[-1][0]:
            issues.append(dict(record,reason="out_of_order"))
        values.append((hz,line,seg))
    results = []
    for batch,item in batches.items():
        expected = item["points"]
        if any(b[0]-a[0]<=2*tol for a,b in zip(expected,expected[1:])):
            raise ValueError(f"Overlapping tolerance windows in batch {batch}")
        values = sorted(records.get(batch,[]))
        identity = dict(zip(GROUP,item["group"]))
        hits = 0
        worst = None
        i = 0
        previous = None
        for hz,line,seg in values:
            record = dict(batch=batch,hz=hz,line=line)
            if previous==hz:
                issues.append(dict(record,reason="duplicate"))
                continue
            previous = hz
            while i<len(expected) and expected[i][0]<hz-tol:
                missing.append(dict(batch=batch,hz=expected[i][0],segment=expected[i][1]))
                i += 1
            if i==len(expected) or expected[i][0]>hz+tol:
                issues.append(dict(record,reason="unexpected"))
                continue
            target,number = expected[i]
            if seg is not None and seg!=number:
                issues.append(dict(record,reason="wrong_segment",segment=seg,expected_segment=number))
                continue
            delta = hz-target
            if worst is None or abs(delta)>abs(worst["delta_hz"]):
                worst = dict(record,expected_hz=target,segment=number,delta_hz=delta)
            if accepted is not None:
                accepted.append(dict(record,expected_hz=target,segment=number,delta_hz=delta))
            hits += 1
            i += 1
        missing.extend(dict(batch=batch,hz=f,segment=s) for f,s in expected[i:])
        results.append(dict(identity,batch=batch,expected=len(expected),matched=hits,worst=worst))
    return dict(batches=results,tolerance_hz=tol,matched=sum(r["matched"] for r in results),
                missing=missing,issues=issues,status="outside" if issues else
                "incomplete" if missing or not results else "within")


def supplement(result, pairs, tol):
    """Only previously missing targets with identical request provenance can be filled."""
    def identity(batch, hz):
        return (*[batch[k] for k in GROUP],hz)

    pending = {identity(result["batches"][p["batch"]-1],p["hz"]):p for p in result["missing"]}
    result["supplements"] = []
    for run,(plan,capture) in enumerate(pairs,1):
        accepted = []
        extra = audit(plan,capture,tol,accepted)
        def key(point):
            batch = extra["batches"][point["batch"]-1]
            return identity(batch,point.get("expected_hz",point["hz"]))

        if not extra["batches"] or any(key(p) not in pending for p in accepted+extra["missing"]):
            raise ValueError(f"Supplement {run} must target only outstanding requests with matching provenance")
        result["issues"].extend(dict(issue,supplement=run) for issue in extra["issues"])
        restored = []
        for hit in accepted:
            original = pending.pop(key(hit))
            batch = result["batches"][original["batch"]-1]
            record = dict(hit,supplement=run,retry_batch=hit["batch"],retry_segment=hit["segment"],
                          batch=original["batch"],segment=original["segment"])
            restored.append(record)
            if batch["worst"] is None or abs(record["delta_hz"])>abs(batch["worst"]["delta_hz"]):
                batch["worst"] = record
            batch["matched"] += 1
            result["matched"] += 1
        result["supplements"].append(dict(plan=str(plan),capture=str(capture),restored=restored,
                                          missing=len(pending),issues=len(extra["issues"])))
    result["missing"] = list(pending.values())
    result["status"] = "outside" if result["issues"] else "incomplete" if pending else "within"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan",type=Path)
    parser.add_argument("capture",type=Path)
    parser.add_argument("--tolerance-hz",default="0")
    parser.add_argument("--supplement",nargs=2,type=Path,action="append",metavar=("PLAN","CAPTURE"),
                        help="Apply a resegmented missing-point plan and its readback, in order")
    parser.add_argument("--retry",type=Path,help="Create a new retest CSV listing only missing points")
    args = parser.parse_args()
    try:
        with localcontext() as ctx:
            ctx.prec = 128
            tol = frequency(args.tolerance_hz)
            result = audit(args.plan,args.capture,tol)
            if args.supplement:
                supplement(result,args.supplement,tol)
        if args.retry:
            with args.retry.open("x",encoding="utf-8",newline="") as stream:
                writer = csv.DictWriter(stream,fieldnames=(*GROUP,"hz"),lineterminator="\n")
                writer.writeheader()
                for point in result["missing"]:
                    batch = result["batches"][point["batch"]-1]
                    writer.writerow(dict({k:batch[k] for k in GROUP},hz=point["hz"]))
        print(json.dumps(result,default=str,ensure_ascii=False,indent=2))
        return {"within":0,"outside":1,"incomplete":3}[result["status"]]
    except (OSError,ValueError,InvalidOperation,csv.Error) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    raise SystemExit(main())
