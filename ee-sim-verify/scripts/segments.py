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


def batch_plan(values, cap, slots, budget=None):
    """Return contiguous batches of (start, exclusive end) segment indices."""
    n = len(values)
    budget = n if budget is None else budget
    # Preserve the global minimum-segment partition if it also packs well.
    packed = []
    for i,j in partition(values,min(cap,budget)):
        if not packed or len(packed[-1])==slots or j-packed[-1][0][0]>budget:
            packed.append([])
        packed[-1].append((i,j))
    if budget>=n or len(packed)<=1:
        return packed

    # Every prefix or suffix of a feasible batch is feasible. Taking the
    # longest legal prefix for each segment, then batch, minimizes batch count.
    full = []
    start = 0
    while start<n:
        stop = min(n,start+budget)
        end = start
        for _ in range(slots):
            first = end
            end += 1
            if cap>1 and end<stop:
                delta = values[end]-values[first]
                end += 1
                while end<stop and end-first<cap and values[end]-values[end-1]==delta:
                    end += 1
            if end==stop:
                break
        full.append([(start+i,start+j) for i,j in partition(values[start:end],cap)])
        start = end

    def score(plan):
        return len(plan),sum(map(len,plan)),sum(j-i==1 for batch in plan for i,j in batch)

    return min((packed,full),key=score)


def convert(path, max_points, max_segments, max_batch_points=None):
    groups = read_requests(path)
    output = io.StringIO(newline="")
    writer = csv.writer(output,lineterminator="\n")
    writer.writerow(FIELDS)
    batches = count = spots = points = 0
    with localcontext() as ctx:
        ctx.prec = 128
        for key,requested in groups.items():
            values = sorted(requested)
            for batch in batch_plan(values,max_points,max_segments,max_batch_points):
                batches += 1
                size = sum(j-i for i,j in batch)
                if len(batch)>max_segments or (max_batch_points is not None and size>max_batch_points):
                    raise ValueError("Sweep batch exceeds capacity")
                for index,(i,j) in enumerate(batch,1):
                    n = j-i
                    step = values[i+1]-values[i] if n>1 else Decimal(0)
                    if any(values[i]+step*k!=values[i+k] for k in range(n)):
                        raise ValueError("Segment does not reproduce requested frequencies")
                    writer.writerow([*key,batches,index,"linear" if n>1 else "spot",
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
    parser.add_argument("--max-batch-points",type=int,help="Maximum total points across all segments per batch")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    if min(args.max_points,args.max_segments)<1 or (args.max_batch_points is not None and args.max_batch_points<1):
        parser.error("All limits must be positive")
    try:
        body,summary = convert(args.requests,args.max_points,args.max_segments,args.max_batch_points)
        with args.out.open("x",encoding="utf-8",newline="") as stream:
            stream.write(body)
        print(json.dumps(summary))
    except (OSError,ValueError,InvalidOperation,csv.Error) as exc:
        parser.error(str(exc))


if __name__=="__main__":
    main()
