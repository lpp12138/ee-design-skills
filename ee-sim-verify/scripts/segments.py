"""Convert retest.py frequency CSV to exact linear sweep segments and spot points."""
import argparse
from collections import deque
import csv
from decimal import Decimal, InvalidOperation, localcontext
import io
import json
from pathlib import Path

GROUP = ("check_id","report","stage","file","reason","source_path")
FIELDS = (*GROUP,"batch","segment","mode","start_hz","stop_hz","points","step_hz")


def read_requests(path):
    groups = {}
    with path.open(encoding="utf-8-sig",newline="") as stream:
        rows = csv.DictReader(stream,strict=True)
        header = rows.fieldnames or []
        if set(header)!=set(GROUP)|{"hz"} or len(header)!=len(GROUP)+1:
            raise ValueError("Expected retest.py frequency CSV with unique columns")
        for row in rows:
            if None in row or None in row.values() or any(not row[k].strip() for k in ("check_id","report","stage","reason")):
                raise ValueError(f"Incomplete request at line {rows.line_num}")
            key = tuple(row[k] for k in GROUP)
            hz = Decimal(row["hz"])
            if (not hz.is_finite() or hz<0 or len(hz.as_tuple().digits)>32 or
                    not -40<=hz.as_tuple().exponent<=40):
                raise ValueError(f"Unsupported frequency at line {rows.line_num}")
            frequencies = groups.setdefault(key,set())
            if hz in frequencies:
                raise ValueError(f"Duplicate request at line {rows.line_num}")
            frequencies.add(hz)
    return groups


def partition(values, cap):
    """Minimize contiguous segments, then isolated points, in linear time."""
    # For a constant step run, keep the best prefix for the last 2..cap points.
    costs = [(0,0)]
    prev = [0]
    candidates = deque()
    for end in range(1,len(values)+1):
        best = (costs[-1][0]+1,costs[-1][1]+1)
        start = end-1
        if end>=2 and cap>=2:
            k = end-2
            if k and values[k+1]-values[k]!=values[k]-values[k-1]:
                candidates.clear()
            while candidates and candidates[0]<end-cap:
                candidates.popleft()
            while candidates and costs[candidates[-1]]>costs[k]:
                candidates.pop()
            candidates.append(k)
            i = candidates[0]
            option = (costs[i][0]+1,costs[i][1])
            if option<best:
                start,best = i,option
        costs.append(best)
        prev.append(start)
    result = []
    end = len(values)
    while end:
        start = prev[end]
        result.append((start,end))
        end = start
    return reversed(result)


def convert(path, max_points, max_segments):
    groups = read_requests(path)
    output = io.StringIO(newline="")
    writer = csv.writer(output,lineterminator="\n")
    writer.writerow(FIELDS)
    batches = count = spots = points = 0
    with localcontext() as ctx:
        ctx.prec = 128
        for key,requested in groups.items():
            values = sorted(requested)
            for index,(i,j) in enumerate(partition(values,max_points)):
                if index%max_segments==0:
                    batches += 1
                n = j-i
                step = values[i+1]-values[i] if n>1 else Decimal(0)
                if any(values[i]+step*k!=values[i+k] for k in range(n)):
                    raise ValueError("Segment does not reproduce requested frequencies")
                writer.writerow([*key,batches,index%max_segments+1,"linear" if n>1 else "spot",
                                 format(values[i],"f"),format(values[j-1],"f"),n,format(step,"f")])
                count += 1
                points += n
                spots += n==1
    return output.getvalue(),dict(groups=len(groups),batches=batches,segments=count,spots=spots,points=points)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requests",type=Path)
    parser.add_argument("--max-points",type=int,required=True,help="Maximum points per linear segment")
    parser.add_argument("--max-segments",type=int,required=True,help="Maximum segments per batch")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    if min(args.max_points,args.max_segments)<1:
        parser.error("Both limits must be positive")
    try:
        body,summary = convert(args.requests,args.max_points,args.max_segments)
        with args.out.open("x",encoding="utf-8",newline="") as stream:
            stream.write(body)
        print(json.dumps(summary))
    except (OSError,ValueError,InvalidOperation,csv.Error) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
