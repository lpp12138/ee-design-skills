"""Run a project verification plan and preserve per-check measurements."""
import argparse
from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
import json
import math
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
from time import monotonic

from sweep import assess


ROOT = Path(__file__).resolve().parents[2]
TOOLS = {
    "skew": "ee-sim-verify", "stub_pair": "ee-pcb-layout",
    "check": "ee-sim-verify", "match": "ee-rf", "cascade": "ee-rf", "deembed": "ee-rf", "tdr": "ee-rf", "pattern": "ee-rf", "delay": "ee-pcb-layout",
    "return_path": "ee-pcb-layout", "stitch": "ee-pcb-layout", "stubs": "ee-pcb-layout", "backdrill": "ee-pcb-layout", "i2c": "ee-pcb-layout",
    "coupon": "ee-pcb-layout",
    "strobe": "ee-pcb-layout", "spi": "ee-pcb-layout",
    "weave_fit": "ee-pcb-layout",
    "kicad_weave": "ee-pcb-layout",
    "weave": "ee-pcb-layout",
    "deskew": "ee-pcb-layout",
    "channel": "ee-pcb-layout",
    "termination": "ee-pcb-layout",
    "placement": "ee-pcb-layout",
    "series_route": "ee-pcb-layout",
    "eye": "ee-pcb-layout",
    "crystal": "ee-pcb-layout",
    "crosstalk": "ee-pcb-layout",
    "group_delay": "ee-rf",
    "frontend": "ee-rf",
    "blockers": "ee-rf",
    "receiver": "ee-rf",
    "spectrum": "ee-rf", "iq": "ee-rf", "iq_balance": "ee-rf", "iq_sweep": "ee-rf",
    "transducer": "ee-rf",
    "osl": "ee-rf",
    "feed": "ee-rf",
    "match_loss": "ee-rf",
    "edge": "ee-rf",
    "xtiming": "ee-rf",
    "xtscope": "ee-rf",
    "coupling": "ee-rf",
    "passivity": "ee-rf",
    "stability": "ee-rf",
    "thermal_fit": "ee-pcb-layout",
    "irdrop": "ee-pcb-layout", "sheet": "ee-pcb-layout", "bridge": "ee-pcb-layout",
    "impedance": "ee-pcb-layout", "adc": "ee-analog-precision", "fft": "ee-analog-precision",
    "mux": "ee-analog-precision",
    "pwm_aperture": "ee-analog-precision",
    "pwm_trigger": "ee-analog-precision",
    "pwm_table": "ee-analog-precision",
    "pwm_validate": "ee-analog-precision",
    "pwm_sense": "ee-analog-precision",
    "current_sense": "ee-analog-precision",
    "tia": "ee-analog-precision",
    "isolation": "ee-analog-precision",
    "dual_feedback": "ee-analog-precision",
    "edges": "ee-analog-precision",
    "jitter": "ee-analog-precision",
    "psrr": "ee-analog-precision",
    "aliasing": "ee-analog-precision",
    "noise": "ee-analog-precision",
    "staircase_plan": "ee-analog-precision",
    "staircase": "ee-analog-precision",
    "histogram": "ee-analog-precision",
    "norton": "ee-power-emi",
    "choke": "ee-power-emi",
    "insertion": "ee-power-emi",
    "burst": "ee-power-emi",
    "transfer": "ee-power-emi",
    "shunt": "ee-power-emi",
    "decap": "ee-power-emi",
    "hotplug": "ee-power-emi",
    "sequence": "ee-power-emi",
    "pdn": "ee-power-emi", "pulse": "ee-power-emi", "prescan": "ee-power-emi", "emi_change": "ee-power-emi", "modes": "ee-power-emi", "rail": "ee-power-emi",
    "ringing": "ee-power-emi",
    "probe_delay": "ee-power-emi",
    "switching": "ee-power-emi",
    "cap_share": "ee-power-emi",
    "cap_current": "ee-power-emi",
    "inductor": "ee-power-emi",
    "flux": "ee-power-emi",
    "snubber": "ee-power-emi",
    "damping": "ee-power-emi",
    "interaction": "ee-power-emi", "loop": "ee-power-emi",
}
LABELS = {"within": "满足", "outside": "超限", "incomplete": "证据不足",
          "unrated": "未评级", "error": "执行异常"}


def metric(data, spec):
    path = spec["path"]
    keys = path if isinstance(path, list) else path.split(".")
    value = data
    for key in keys:
        if value is None:
            break
        value = value[int(key)] if isinstance(value, list) else value[key]
    lower, upper = spec.get("min"), spec.get("max")
    if lower is not None and upper is not None and lower > upper:
        raise ValueError(f"{path}: min exceeds max")
    bounds = [x for x in (lower, upper) if x is not None]
    if not all(math.isfinite(x) for x in bounds):
        raise ValueError(f"{path}: invalid bound")
    margin = None
    if value is not None and bounds:
        if not math.isfinite(value):
            raise ValueError(f"{path}: nonfinite measurement")
        margins = []
        if lower is not None:
            margins.append(value-lower)
        if upper is not None:
            margins.append(upper-value)
        margin = min(margins)
    return dict(label=spec.get("label", str(path)), value=value, unit=spec.get("unit", ""),
                lower=lower, upper=upper, margin=margin, rated=bool(bounds))


def classify(tool, data, code, metrics):
    if tool == "group_delay":
        # The standalone CLI returns 1 for both inconclusive and failed measurements.
        status = data["status"]
        if status not in ("measured", "within", "over", "uncertain", "incomplete", "mixed_aperture"):
            raise ValueError(f"Unknown delay status: {status}")
        if code != int(status not in ("within", "measured")):
            raise ValueError(f"Inconsistent delay result: {status}, exit {code}")
        status = {"measured": "unrated", "uncertain": "unconfirmed", "incomplete": "unconfirmed",
                  "mixed_aperture": "unconfirmed"}.get(status, status)
        if status == "unconfirmed":
            code = 3
    elif tool == "pdn":
        status = data["cases"][data["worst_case"]]["status"]
    elif tool in ("fft", "match", "pattern"):
        status = "unrated"
    elif tool == "adc":
        status = data["deterministic_status"]
    elif tool in ("impedance", "delay"):
        status = data["status"]
    else:
        status = data["sampled_status"]
    expected = {"within": 0, "unrated": 0, "below": 1, "over": 1, "under": 1,
                "partial": 3 if tool in ("choke", "norton", "coupon", "spectrum", "iq") else 2, "unconfirmed": 3}
    if expected[status] != code:
        raise ValueError(f"Inconsistent result: {status}, exit {code}")
    rated = [m for m in metrics if m["rated"]]
    outside = code == 1 or (tool == "prescan" and data["below_reserve"] > 0)
    outside |= any(m["margin"] is not None and m["margin"] < 0 for m in rated)
    incomplete = code in (2, 3) or data.get("incomplete", False) or any(m["value"] is None for m in rated)
    if tool == "group_delay":
        window_states = {w.get("delay_status") for w in data["windows"]}
        outside |= "over" in window_states
        incomplete |= "uncertain" in window_states or data.get("ripple_status") == "uncertain"
    if tool == "skew" and data.get("skew_unconfirmed"):
        incomplete = True
    if outside:
        return "outside", incomplete
    if incomplete:
        return "incomplete", True
    return ("unrated" if not rated and status == "unrated" else "within"), False


def invoke(command, directory, cancel, start, timeout):
    deadline = start + timeout if timeout is not None else None
    if deadline is not None and monotonic() >= deadline:
        raise subprocess.TimeoutExpired(command, timeout)
    if cancel.is_set():
        raise InterruptedError("Plan cancelled")
    group = os.name == "posix"
    with tempfile.TemporaryDirectory() as tmp, subprocess.Popen(
            command, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=dict(os.environ,TMPDIR=tmp,TEMP=tmp,TMP=tmp), text=True, start_new_session=group) as proc:
        while not cancel.is_set():
            interval = .25 if deadline is None else min(.25, deadline - monotonic())
            if interval <= 0:
                break
            try:
                stdout,stderr = proc.communicate(timeout=interval)
                return subprocess.CompletedProcess(command,proc.returncode,stdout,stderr)
            except subprocess.TimeoutExpired:
                continue
        # Include uv and simulator descendants when the platform supports process groups.
        def stop(force=False):
            try:
                if group:
                    os.killpg(proc.pid,signal.SIGKILL if force else signal.SIGTERM)
                elif force:
                    proc.kill()
                else:
                    proc.terminate()
            except ProcessLookupError:
                pass
        stop()
        try:
            _, stderr = proc.communicate(timeout=1)
        except subprocess.TimeoutExpired:
            stop(force=True)
            _, stderr = proc.communicate()
        if not cancel.is_set():
            raise subprocess.TimeoutExpired(command, timeout, stderr=stderr)
        raise InterruptedError("Plan cancelled")


def execute(tool, script, args, item, directory, record, cancel):
    start = monotonic()

    def run(command):
        return invoke(command, directory, cancel, start, record.get("timeout_s"))

    with script.open(encoding="utf-8-sig") as source:
        metadata = source.readline().strip()=="# /// script"
    runner = ["uv", "run"] if metadata else [sys.executable]
    if "routes" not in item:
        return run([*runner, script, *args])
    if tool != "delay":
        raise ValueError("Only delay supports routes")
    routes = item["routes"]
    cmd = ["uv", "run", script.with_name("kicad_routes.py"), routes["board"], routes["config"]]
    if "stack_report" in routes:
        cmd.extend(["--stack-report", routes["stack_report"]])
    extracted = run(cmd)
    if extracted.returncode:
        raise ValueError(extracted.stderr.strip() or "KiCad extraction failed")
    record["routes_csv"] = extracted.stdout
    if extracted.stderr:
        record["extraction_log"] = extracted.stderr.strip()
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "paths.csv"
        data.write_text(extracted.stdout, encoding="utf-8")
        return run([*runner, script, data, *args])


# Producer, output option, and compatible consumer. Inputs always come
# from this invocation, even when the requested checks are out of order.
# None passes the complete JSON result to the consumer.
LINKS = {"backdrill": (None, "stub_pair"), "stub_pair": ("--touchstone", "skew"),
         "staircase_plan": (None, "staircase"),
         "iq": ("--csv", "spectrum"),
         "cascade": ("--export", ("group_delay", "tdr")), "deembed": ("--export", ("group_delay", "tdr")),
         "osl": ("--export", "feed"),
         "pwm_table": (None, "pwm_trigger"),
         "feed": ("--export", "match_loss"), "norton": ("--export", "choke"), "modes": ("--csv", "choke"),
         "insertion": ("--impedance", "interaction")}


def index(report):
    rows = {}
    for row in report["results"]:
        key = row["spec"]["id"]
        if not isinstance(key, str) or not key.strip() or key in rows:
            raise ValueError(f"Missing or duplicate check ID: {key}")
        if row["status"] not in LABELS:
            raise ValueError(f"Unknown status for {key}")
        rows[key] = row
    if not rows:
        raise ValueError("Expected project results")
    return rows


def compatible(link, tool):
    targets = link[1]
    return tool in targets if isinstance(targets, tuple) else tool == targets


def source_id(item, specs):
    ref = item.get("input_from")
    if isinstance(ref, str) and ref in specs:
        link = LINKS.get(specs[ref].get("tool"))
        if link and compatible(link, item.get("tool")):
            return ref
    return None


def select_checks(checks, only, rerun):
    if not only and not rerun:
        return checks, None
    requested = set(only)
    if rerun:
        prior = index(json.loads(rerun.read_text(encoding="utf-8-sig")))
        requested.update(key for key, row in prior.items()
                         if row["status"] != "within" or row.get("incomplete"))
    if not requested:
        raise ValueError("No outstanding checks in the report. Omit --rerun-from to run the full plan.")
    by_id = {item["id"]: item for item in checks}
    unknown = requested.difference(by_id)
    if unknown:
        raise ValueError("Unknown check IDs in current plan: " + ", ".join(sorted(unknown)))
    selected = requested.copy()
    pending = list(selected)
    while pending:
        ref = source_id(by_id[pending.pop()], by_id)
        if ref and ref not in selected:
            selected.add(ref)
            pending.append(ref)
    scope = dict(total=len(checks), requested=[k for k in by_id if k in requested],
                 dependencies=[k for k in by_id if k in selected and k not in requested],
                 omitted=[k for k in by_id if k not in selected])
    return [item for key, item in by_id.items() if key in selected], scope


def valid_timeout(value):
    if type(value) not in (float, int) or not 0 < value <= sys.float_info.max:
        raise ValueError("timeout_s must be a finite positive number of seconds")
    return value


def run_plan(checks, directory, jobs=1, progress=False, timeout=None):
    if timeout is not None:
        valid_timeout(timeout)
    if jobs < 1:
        raise ValueError("--jobs must be at least 1")
    specs = {item["id"]: item for item in checks}
    results, consumers = {}, {}
    cancel = Event()

    started = {}

    def notify(key, state):
        if not progress:
            return
        event = dict(id=key, state=state, completed=len(results), total=len(specs))
        if state == "started":
            started[key] = monotonic()
        else:
            event["elapsed_s"] = round(monotonic() - started.pop(key), 6)
            if results[key].get("timed_out"):
                event.update(timed_out=True, timeout_s=results[key]["timeout_s"])
        print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)

    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for key,item in specs.items():
            ref = source_id(item, specs)
            if ref:
                consumers.setdefault(ref, []).append(key)
                if ref not in files:
                    producer = specs[ref]["tool"]
                    ext = ("json" if LINKS[producer][0] is None else
                           {"osl": "s1p", "feed": "s1p", "stub_pair": "s4p",
                            "cascade": "s2p", "deembed": "s2p"}.get(producer, "csv"))
                    files[ref] = Path(tmp)/f"input-{len(files)}.{ext}"
        # A producer may itself depend on another check. Only roots start ready.
        waiting = {key for keys in consumers.values() for key in keys}
        ready = deque(key for key in files if key not in waiting)
        ready.extend(key for key in specs if key not in files and key not in waiting)
        active = {}
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            try:
                while ready or active:
                    while ready and len(active)<jobs:
                        key = ready.popleft()
                        ref = specs[key].get("input_from")
                        prior = {ref:results[ref]} if isinstance(ref,str) and ref in results else {}
                        notify(key,"started")
                        future = pool.submit(run_one,specs[key],directory,output=files.get(key),
                                             inputs=files,previous=prior,cancel=cancel,timeout=timeout)
                        active[future] = key
                    done,_ = wait(active,return_when=FIRST_COMPLETED)
                    for future in done:
                        key = active.pop(future)
                        results[key] = future.result()
                        notify(key,results[key]["status"])
                        ready.extendleft(reversed(consumers.get(key,[])))
            finally:
                cancel.set()
        return [results[key] for key in specs]


def run_one(item, directory, output=None, inputs=None, previous=None, cancel=None, timeout=None):
    record = dict(spec=item, status="error", metrics=[], incomplete=False)
    try:
        if "timeout_s" in item or timeout is not None:
            record["timeout_s"] = valid_timeout(item.get("timeout_s", timeout))
        tool = item["tool"]
        script = ROOT / TOOLS[tool] / "scripts" / (tool+".py")
        args = item.get("args", [])
        if not isinstance(args, list) or not all(isinstance(v, str) for v in args):
            raise ValueError("args must be a list of strings")
        if "input_from" in item:
            ref = item["input_from"]
            if (not isinstance(ref,str) or not inputs or ref not in inputs or ref not in previous
                    or not compatible(LINKS[previous[ref]["spec"]["tool"]], tool)):
                raise ValueError(f"Missing or incompatible input_from: {ref}")
            if previous[ref]["status"] == "error":
                raise ValueError(f"Cannot use {ref}: {previous[ref]['error']}")
            if tool == "skew":
                if not inputs[ref].exists():
                    return dict(record, status="incomplete", incomplete=True,
                                error=f"{ref} 缺少配对切片，无法导出 S4P")
                if "--ports" not in args:
                    args = [*args, "--ports", "1", "2", "3", "4"]
            if tool == "feed" and not inputs[ref].exists():
                return dict(record, status="incomplete", incomplete=True,
                            error=f"{ref} 未导出完整校准 S1P，无法去嵌")
            if tool == "match_loss":
                if any(arg.split("=")[0] in ("--load","--feed-report") for arg in args):
                    raise ValueError("Choose input_from or a standalone load or feed report")
                if not inputs[ref].exists():
                    return dict(record,status="incomplete",incomplete=True,
                                error=f"{ref} 未能还原完整的无源负载 S1P")
                args = [*args,"--feed-report",str(inputs[ref].with_suffix(".json"))]
            elif tool == "staircase":
                if any(arg.split("=")[0] == "--plan" for arg in args):
                    raise ValueError("Choose input_from or --plan")
                if previous[ref]["data"]["selected"] is None:
                    return dict(record, status="incomplete", incomplete=True,
                                error=f"{ref} 未找到满足检出率要求的采样方案")
                args = [*args, "--plan", str(inputs[ref])]
            elif tool == "choke":
                if any(arg.split("=")[0] == "--capture" for arg in args):
                    raise ValueError("Choose input_from or --capture")
                args = [*args, "--capture", str(inputs[ref])]
            else:
                args = [str(inputs[ref]), *args]
        if output is not None and LINKS[tool][0] is not None:
            option = LINKS[tool][0]
            if any(arg.split("=")[0] == option for arg in args):
                raise ValueError(f"Remove {option} when exporting to another check")
            args = [*args, option, str(output)]
        result = execute(tool, script, args, item, directory, record, cancel or Event())
        record["exit_code"] = result.returncode
        if result.stderr:
            record["stderr"] = result.stderr.strip()
        if not result.stdout.strip():
            raise ValueError(result.stderr.strip() or "No JSON output")
        data = json.loads(result.stdout)
        if tool == "skew" and "input_from" in item:
            if data["ports"] != [1, 2, 3, 4]:
                raise ValueError("Generated S4P requires --ports 1 2 3 4")
            model = previous[ref]["data"]
            data.update(file=ref, sample=model["sample"], nets=model["nets"],
                        model_case=model["export_case"], model_status=previous[ref]["status"])
            if data["first_hz"] == model["start_hz"] and data["last_hz"] == model["stop_hz"]:
                case = model["cases"][model["export_case"]]
                data["readback_delta_db"] = data["max_scd_db"] - case["max_scd_db"]
            else:
                data["readback_delta_db"] = None
        if tool in ("stub_pair", "skew") and "input_from" in item and previous[ref]["incomplete"]:
            data["incomplete"] = True
            record["incomplete_from"] = ref
        if tool in ("group_delay", "tdr") and "input_from" in item:
            parent = previous[ref]
            data["network_from"] = ref
            if tool == "tdr":
                data["file"] = ref
            if parent["incomplete"]:
                record["incomplete_from"] = ref
                data["incomplete"] = True
        if tool == "spectrum" and "input_from" in item:
            data.update(file=ref, source_path=previous[ref]["data"]["source_path"])
            if previous[ref]["incomplete"]:
                data["incomplete"] = True
                record["incomplete_iq"] = ref
        record["data"] = data
        if tool in ("feed", "match_loss") and "input_from" in item:
            parent = previous[ref]
            if tool == "feed":
                # Keep the actual OSL source files for retest, not the temporary S1P.
                measured = data["inputs"].pop("measured")
                for name, stage in parent["data"]["inputs"].items():
                    data["inputs"]["osl_"+name] = dict(stage, interpolated_hz=measured["interpolated_hz"])
            else:
                data["inputs"] = parent["data"]["inputs"]
                data["file"] = ref
                data.pop("source_path", None)
            # A parent's return-loss target does not rate the next reference plane.
            missing = list(parent.get("missing_coverage_from", []))
            if parent.get("coverage", {}).get("incomplete"):
                missing.append(ref)
            if missing:
                record["missing_coverage_from"] = missing
                data["incomplete"] = True
        if output is not None and tool in ("osl", "feed"):
            if output.exists():
                record["export_s1p"] = output.read_text(encoding="ascii")
                data["exported"] = "export_s1p"
                if tool == "feed":
                    output.with_suffix(".json").write_text(json.dumps(data,allow_nan=False),encoding="utf-8")
        elif output is not None and tool in ("cascade", "deembed"):
            record["export_s2p"] = output.read_text(encoding="ascii")
            data["exported"] = "export_s2p"
        elif output is not None and tool == "stub_pair":
            if output.exists():
                record["export_s4p"] = output.read_text(encoding="ascii")
                data["exported"] = "export_s4p"
            elif not data.get("incomplete"):
                raise ValueError("Expected S4P from stub_pair")
        elif output is not None and LINKS[tool][0] is None:
            output.write_text(result.stdout, encoding="utf-8")
        elif output is not None:
            record["export_csv"] = output.read_text(encoding="utf-8")
        for spec in item.get("metrics", []):
            record["metrics"].append(metric(data, spec))
        record["status"], record["incomplete"] = classify(tool, data, result.returncode, record["metrics"])
        if tool == "tia" and "tail_upper_pct" in data["installed"]:
            bounds = data["installed"]["tail_upper_pct"]
            for spec in item.get("metrics", []):
                path = spec["path"]
                keys = path if isinstance(path, list) else path.split(".")
                for name, bound in bounds.items():
                    if (keys == ["installed","worst",name+"_pct","value"]
                            and spec.get("max") is not None and bound > spec["max"]):
                        record.setdefault("tia_tail_pending", {})[name] = spec["max"]
                        record["incomplete"] = True
                        if record["status"] != "outside":
                            record["status"] = "incomplete"
        coverage = assess(tool, data, item.get("sweep"))
        if coverage is not None:
            if tool == "group_delay" and "original_hz" in data:
                coverage["original_hz"] = data["original_hz"]
            record["coverage"] = coverage
            if coverage["incomplete"]:
                record["incomplete"] = True
                if record["status"] != "outside":
                    record["status"] = "incomplete"
    except subprocess.TimeoutExpired as exc:
        record["timed_out"] = True
        record["error"] = f"{tool} timed out after {record['timeout_s']:g} s"
        if exc.stderr:
            record["stderr"] = exc.stderr.strip()
    except (ValueError, KeyError, OSError, IndexError, TypeError, AttributeError) as exc:
        record["status"] = "error"
        record["error"] = str(exc)
    return record


def frequency_label(value):
    return str(value).removesuffix(".0")


def cell(value):
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.7g}"
    return str(value).replace("|", "&#124;").replace("\n", " ")


def measurement(m):
    bounds = []
    for key, sign in [("lower", "≥"), ("upper", "≤")]:
        if m[key] is not None:
            bounds.append(sign+cell(m[key]))
    text = f'{cell(m["label"])} {cell(m["value"])} {cell(m["unit"])}'
    if bounds:
        text += f'（{"，".join(bounds)}，裕量 {cell(m["margin"])}）'
    return text


def markdown(report):
    counts = " · ".join(f"{label} {report['counts'].get(k, 0)}" for k, label in LABELS.items())
    lines = [f'# {cell(report["title"])}', "", report["utc"], "", counts, "",
             "| 编号 | 检查 | 证据 | 结果 | 观测值 | 判据来源 |",
             "| --- | --- | --- | --- | --- | --- |"]
    if "scope" in report:
        scope = report["scope"]
        mode = "局部复跑" if scope["omitted"] else "全项复跑"
        heading = [f'**{mode} · {len(report["results"])}/{scope["total"]} 项**', "",
                   "- 指定检查 " + "、".join(map(cell, scope["requested"])),
                   "- 自动补齐 " + ("、".join(map(cell, scope["dependencies"])) or "无"), ""]
        if scope["omitted"]:
            heading.extend([f'<details><summary>未运行 {len(scope["omitted"])} 项</summary>', "",
                            "、".join(map(cell, scope["omitted"])), "", "</details>", ""])
        lines[4:4] = heading
    for row in report["results"]:
        spec = row["spec"]
        details = "<br>".join(measurement(m) for m in row["metrics"])
        if row.get("error"):
            details = cell(row["error"].splitlines()[-1])
        if "input_from" in spec:
            details = f'输入 {spec["input_from"]}<br>' + details
        if row.get("missing_coverage_from"):
            details += "<br>上游频点不足 " + "、".join(row["missing_coverage_from"])
        if row.get("incomplete_from"):
            details += f'<br>上游证据不足 {cell(row["incomplete_from"])}'
        if spec.get("tool") == "stub_pair" and row.get("data", {}).get("reason"):
            details += "<br>缺少完整的同板切片配对"
        if spec.get("tool") == "skew" and "model_case" in row.get("data", {}):
            data = row["data"]
            details += f'<br>样板 {cell(data["sample"])}，导出组合 {cell(data["model_case"])}'
        if spec.get("tool") == "skew" and row.get("data", {}).get("max_abs_skew_limit_ps") is not None:
            data = row["data"]
            details += (f'<br>绝对偏斜上限 {data["max_abs_skew_limit_ps"]:g} ps，'
                        f'超限 {data["skew_violations"]} 段，待复核 {data["skew_unconfirmed"]} 段')
            worst = data["worst_skew_interval"]
            if worst:
                details += (f'<br>{frequency_label(worst["start_hz"])} 至 '
                            f'{frequency_label(worst["stop_hz"])} Hz，'
                            f'P−N {worst["skew_ps"]:.6g} ± {worst["error_ps"]:.6g} ps，'
                            f'裕量 {worst["margin_ps"]:.6g} ps')
        if spec.get("tool") == "skew" and "comparison" in row.get("data", {}):
            diff = row["data"]["comparison"]
            details += (f'<br>外部对照 {cell(diff["file"])}，覆盖 {diff["compared"]}/{diff["requested"]} 点'
                        f'，复数误差超限 {diff["violations"]} 点')
        if row.get("incomplete_iq"):
            details += f'<br>上游采样待复核 {row["incomplete_iq"]}'
        if spec.get("tool") == "tdr" and "dc_method" in row.get("data", {}):
            data = row["data"]
            details += f'<br>端口 {data["port"]}，直流 {cell(data["dc_method"])}，窗函数 {cell(data["window"])}'
            if data["interpolated_hz"]:
                details += f'<br>含 {len(data["interpolated_hz"])} 个插值点，未计算时域阻抗'
            else:
                details += (f'<br>频率步进 {frequency_label(data["df_hz"])} Hz，'
                            f'最大偏差位置 {data["worst"]["ns"]:.6g} ns')
            if data.get("distance_model"):
                loc = data["worst"]["location"]
                names = "、".join(map(cell, loc["segments"]))
                if loc["flags"]:
                    details += "<br>最大偏差位置范围超出参考面或路径边界"
                else:
                    details += f'<br>最大偏差位置 {loc["min_mm"]:.6g} 至 {loc["max_mm"]:.6g} mm'
                if data["distance_model"].get("reverse_path") and not loc["flags"]:
                    details += (f'<br>从路径表起点计 {loc["path_min_mm"]:.6g} 至 '
                                f'{loc["path_max_mm"]:.6g} mm')
                if names:
                    details += f'，候选段 {names}'
                if "dc_sensitivity" in data:
                    details += "（按直流区间中点）"
            if "dc_sensitivity" in data:
                dc = data["dc_sensitivity"]
                details += (f'<br>直流反射系数 {dc["gamma"][0]:.6g} 至 {dc["gamma"][1]:.6g}，'
                            f'阻抗包络 {dc["minimum_ohm"]:.6g} 至 {dc["maximum_ohm"]:.6g} Ω')
                if "passing_gamma" in dc:
                    feasible = dc["passing_gamma"]
                    details += (f'<br>全窗满足的直流范围 {feasible[0]:.6g} 至 {feasible[1]:.6g}'
                                if feasible else '<br>无直流取值可使全窗满足')
        if spec.get("tool") == "group_delay" and "band" in row.get("data", {}):
            data = row["data"]
            band = data["band"]
            labels = {"within": "满足", "over": "超限", "measured": "未设限",
                      "uncertain": "误差跨限", "incomplete": "窗口不足或缺测",
                      "mixed_aperture": "孔径不一致"}
            details += (f'<br>{data["trace"]} {frequency_label(band["lo_hz"])} 至 '
                        f'{frequency_label(band["hi_hz"])} Hz，{len(data["windows"])} 个有效窗口，'
                        f'{labels[data["status"]]}')
            if "rescan_steps" in data:
                turns = sum(bool(s["extra_phase_turns"]) for s in data["rescan_steps"])
                details += f'<br>加密复测，{turns} 段检出整圈差异'
            if data["ripple_range_ns"] is not None:
                low, high = data["ripple_range_ns"]
                details += f'<br>峰峰值范围 {low:.6g} 至 {high:.6g} ns，{labels[data["ripple_status"]]}'
            w = data["worst_delay_window"]
            if w:
                details += (f'<br>最差时延窗口中心 {frequency_label(w["center_hz"])} Hz，'
                            f'孔径 {frequency_label(w["aperture_hz"])} Hz，'
                            f'{w["delay_ns"]:.6g} ± {w["error_ns"]:.6g} ns，{labels[w["delay_status"]]}')
            for step in data["rejected_steps"][:3]:
                details += (f'<br>无效区间 {frequency_label(step["lo_hz"])} 至 '
                            f'{frequency_label(step["hi_hz"])} Hz，{cell(step["reason"])}')
        if spec.get("tool") == "stability" and row.get("data",{}).get("coverage"):
            audit = row["data"]["coverage"]
            if audit["limit_hz"] is not None:
                details += (f'<br>最大允许间隔 {frequency_label(audit["limit_hz"])} Hz，'
                            f'补扫 {len(audit["segments"])} 段，共 {audit["additional_points"]} 点')
                if audit["proposed_hz"] and len(audit["proposed_hz"])<=10:
                    details += "<br>建议补测 " + "、".join(frequency_label(f) for f in audit["proposed_hz"]) + " Hz"
                for segment in audit["segments"][:3]:
                    details += (f'<br>{frequency_label(segment["start_hz"])} 至 '
                                f'{frequency_label(segment["stop_hz"])} Hz，新增 {segment["additional_points"]} 点')
            for group in audit["failure_groups"][:5]:
                why = {"conditional":"无条件判据未通过","mu_floor":"双向 μ 裕量不足",
                       "bounded":"受限端接未通过"}[group["reason"]]
                details += (f'<br>{why}，{frequency_label(group["start_hz"])} 至 '
                            f'{frequency_label(group["stop_hz"])} Hz，共 {group["count"]} 个采样点')
        if spec.get("tool") == "stability" and row.get("data",{}).get("bounded"):
            bound = row["data"]["bounded"]
            details += (f'<br>源反射幅度 ≤ {bound["source_max"]:g}，负载反射幅度 ≤ {bound["load_max"]:g}'
                        f'，受限范围未通过 {bound["violations"]} 点，不替代无条件判据')
            if bound["failed_hz"]:
                details += f'，首处 {frequency_label(bound["failed_hz"][0])} Hz'
            joint = bound["joint"]
            if joint["status"] == "strict":
                details += (f'<br>两端回波损耗共同下降的临界值 {joint["margin_db"]:+.6g} dB'
                            f'（{frequency_label(joint["at_hz"])} Hz），变化必须严格小于该值')
            else:
                details += '<br>两端同步放宽至被动上限未触及临界点，零反射端保持匹配'
            for key, label in (("source_boundary","源端"),("load_boundary","负载端")):
                edge = bound[key]
                details += f'<br>固定对端范围时，{label}'
                if edge["status"] == "all_passive":
                    details += "全部被动反射范围内未检出奇异组合"
                elif edge["status"] == "blocked":
                    details += f'即使完全匹配仍有风险（{frequency_label(edge["at_hz"])} Hz）'
                else:
                    details += (f'反射幅度需严格小于临界值（约 {edge["critical_abs"]:.7g}），'
                                f'回波损耗需高于约 {edge["critical_rl_db"]:.6g} dB'
                                f'（{frequency_label(edge["at_hz"])} Hz）')
        if spec.get("tool") == "return_path" and row.get("data", {}).get("detour_requested"):
            for name, net in row["data"]["nets"].items():
                if net.get("gaps"):
                    details += f'<br>{cell(name)} 中心线缺口 {len(net["gaps"])} 处'
                    merged = [g["fragments"] for g in net["gaps"] if "fragments" in g]
                    if merged:
                        details += f'，其中 {len(merged)} 处跨越多段走线（共 {sum(map(len,merged))} 个片段）'
                    if net["max_extra_mm"] is not None:
                        details += f'，已求解路径最大几何增量 {net["max_extra_mm"]:.5g} mm'
                    if net["unrouted_gaps"]:
                        details += f'，未求得同层路径 {net["unrouted_gaps"]} 处'
                    if net.get("blocked_joins"):
                        first = net["blocked_joins"][0]
                        x,y = first["at_mm"]
                        details += (f'，{len(net["blocked_joins"])} 个接点邻近同网焊盘或过孔，'
                                    f'首处 ({x:g}, {y:g}) mm 暂不拼接')
                        envelopes = sum(any(c.get("model") == "envelope" for c in j["contacts"])
                                        for j in net["blocked_joins"])
                        if envelopes:
                            details += f'，其中 {envelopes} 处使用标称外接圆，需复核焊盘铜形'
                    limited = sum(g["detour"]["status"] == "vertex_limit" for g in net["gaps"])
                    if limited:
                        details += f'，其中 {limited} 处局部搜索无法确认最短路径'
        if spec.get("tool") == "tia" and row.get("data", {}).get("criteria", {}).get("diode_cases"):
            installed = row["data"]["installed"]
            noise = installed["cases"][installed["worst"]["noise_uv"]["case_index"]]
            details += (f'<br>最高噪声工况 {cell(noise["sensor"]["name"])}，'
                        f'并联电阻贡献 {noise["contributions_uv"]["shunt"]:.5g} µV RMS'
                        f'<br>最小带宽工况 {cell(installed["worst"]["bandwidth_hz"]["sensor"])}')
        if spec.get("tool") == "tia" and row.get("data", {}).get("criteria", {}).get("pulse"):
            installed = row["data"]["installed"]
            pulse = row["data"]["criteria"]["pulse"]
            if "startup_cycles" in pulse:
                bounds = installed["tail_upper_pct"]
                confirmed = installed["tail_confirmed"] and not row.get("tia_tail_pending")
                verdict = "限值内" if confirmed else "未确认，请增加逐拍数"
                details += (f'<br>启动前 {pulse["startup_cycles"]} 拍及稳态判定'
                            f'，后续采样、恢复上界 {bounds["capture"]:.6g}%、{bounds["recovery"]:.6g}%'
                            f'（{verdict}）')
            elif "period_ns" in pulse:
                details += f'<br>周期稳态判定，周期 {pulse["period_ns"]:g} ns，首拍仅供对照'
            for key, label in (("capture","上升沿后采样"), ("recovery","下降沿后恢复")):
                case = installed["cases"][installed["worst"][key+"_pct"]["case_index"]]
                peak = case[key]
                details += (f'<br>{label}最差误差 {peak["abs_pct"]:.5g}% @ {peak["at_ns"]:.6g} ns'
                            f'，偏差 {peak["error_mv"]:+.5g} mV，总反馈电容 {case["total_cf_pf"]:.5g} pF')
                if "steady" in case:
                    stage = f'第 {peak["cycle"]} 拍' if peak["cycle"] else "稳态"
                    details += f'，最差在{stage}，同工况稳态 {case["steady"][key]["abs_pct"]:.6g}%'
                if "first" in case:
                    details += (f'，同工况首拍 {case["first"][key]["abs_pct"]:.5g}%'
                                f'，稳态上升沿前 {case["pre_edge_mv"]:+.5g} mV')
        if spec.get("tool") == "sequence" and "events" in row.get("data", {}):
            data = row["data"]
            for key, event in data["events"].items():
                if event["reasons"]:
                    details += f'<br>{cell(key)} {cell(", ".join(event["reasons"]))}'
            for check in data["delays"]:
                label = {"within":"满足", "over":"超限", "unconfirmed":"待复核"}[check["status"]]
                details += f'<br>{cell(check["source"])} → {cell(check["destination"])} {label}'
                if check["delay_s"]:
                    low, high = check["delay_s"]
                    details += f' {low*1e6:.6g} 至 {high*1e6:.6g} μs'
            for hold in data.get("valid_before", []):
                label = {"within":"满足", "over":"过短", "unconfirmed":"待复核"}[hold["status"]]
                details += f'<br>{cell(hold["before_event"])} 前共同稳定时间{label}'
                if hold["duration_s"]:
                    low, high = hold["duration_s"]
                    details += f' {low*1e6:.6g} 至 {high*1e6:.6g} μs'
                    if hold["clipped_at_start"]:
                        details += "（限记录窗口）"
                details += f'，要求至少 {hold["min_valid_s"]*1e6:.6g} μs'
                for rail in hold["rails"]:
                    low, high = rail["duration_s"]
                    details += f'<br>{cell(rail["column"])} 窗内 {low*1e6:.6g} 至 {high*1e6:.6g} μs'
                if hold["reasons"]:
                    details += f'，{cell(", ".join(hold["reasons"]))}'
            for cycle in data.get("power_cycles", []):
                label = {"within":"满足", "over":"过短", "unconfirmed":"待复核"}[cycle["status"]]
                details += f'<br>{cell(", ".join(cycle["columns"]))} 共同低电压保持时间{label}'
                if "before_event" in cycle:
                    details += f'（紧邻 {cell(cycle["before_event"])} 之前）'
                    if cycle["crossing_s"]:
                        low, high = cycle["crossing_s"]
                        details += f'，边沿 {low*1e3:.6g} 至 {high*1e3:.6g} ms，保持'
                if cycle["duration_s"]:
                    low, high = cycle["duration_s"]
                    details += f' {low*1e3:.6g} 至 {high*1e3:.6g} ms'
                details += f'，要求至少 {cycle["min_off_s"]*1e3:.6g} ms'
                if cycle["reasons"]:
                    details += f'，{cell(", ".join(cycle["reasons"]))}'
            for tr in data.get("transitions", []):
                label = {"within":"满足", "over":"超限", "unconfirmed":"待复核"}[tr["status"]]
                edge = "上升" if tr["edge"] == "rise" else "下降"
                details += f'<br>{cell(tr["column"])} {edge}时间 {label}'
                if tr["duration_s"]:
                    low, high = tr["duration_s"]
                    details += f' {low*1e6:.6g} 至 {high*1e6:.6g} μs'
                if tr["reasons"]:
                    details += f'，{cell(", ".join(tr["reasons"]))}'
            for ramp in data.get("ramps", []):
                label = {"within":"满足", "over":"超限", "unconfirmed":"待复核"}[ramp["status"]]
                event = "上电回落" if ramp["edge"] == "rise" else "掉电反弹"
                details += f'<br>{cell(ramp["column"])} {event} {label}'
                if ramp["reverse_range_v"]:
                    low, high = ramp["reverse_range_v"]
                    details += f'，最大反向变化 {low*1e3:.6g} 至 {high*1e3:.6g} mV'
                if ramp["confirmed_pair_s"]:
                    a, b = ramp["confirmed_pair_s"]
                    details += f'，采样点 {a*1e6:.6g} 与 {b*1e6:.6g} μs'
                if ramp["reasons"]:
                    details += f'，{cell(", ".join(ramp["reasons"]))}'
            for track in data.get("tracking", []):
                label = {"within":"满足", "over":"超限", "unconfirmed":"待复核"}[track["status"]]
                details += f'<br>{cell(track["positive"])} − {cell(track["negative"])} {label}'
                if track["range_v"]:
                    low, high = track["range_v"]
                    details += f'，包络 {low:.6g} 至 {high:.6g} V'
                if track["violations"]:
                    details += (f'，确认超限 {track["violations"]} 点，'
                                f'首次 {track["first_violation_s"]*1e6:.6g} μs')
                if track["reasons"]:
                    details += f'，{cell(", ".join(track["reasons"]))}'
        if spec.get("tool") == "hotplug" and row.get("data", {}).get("criteria"):
            inputs = row["data"]["criteria"]
            for name, case in inputs.get("cases", {"输入": inputs}).items():
                if "source_trace" in case:
                    trace = case["source_trace"]
                    details += (f'<br>{cell(name)} 电源波形 {cell(trace["csv"])}，'
                                f'{trace["samples"]} 点，最大间隔 {trace["observed_gap_ns"]:g} ns，'
                                f'末值 {trace["final_v"]:g} V')
        if spec.get("tool") == "hotplug" and row.get("data", {}).get("candidates"):
            sweep = row["data"]
            selected = sweep["selected"]
            details += (f'<br>通过 {sweep["passing_count"]} 组，待确认 {sweep["pending_count"]} 组')
            if selected is None:
                details += "<br>无已通过全部工况的方案"
            else:
                chosen = sweep["candidates"][selected]
                key = chosen["limiting"]
                case = chosen["worst"][key]["case"]
                part = sweep["criteria"]["candidates"][selected]
                details += (f'<br>已验证方案中优先 {cell(selected)}（{part["ohm"]:g} Ω，{part["uf"]:g} µF），'
                            f'最小相对裕量 {chosen["headroom_pct"]:.4g}%（{cell(case)}，{key}）')
            for name, option in list(sweep["candidates"].items())[:8]:
                if option["failed_cases"]:
                    details += f'<br>{cell(name)} 超限工况 ' + "、".join(map(cell, option["failed_cases"][:5]))
        if spec.get("tool") == "rail" and "time_ac_rms_mv" in row.get("data",{}):
            rail = row["data"]
            details += f'<br>样点等权交流 RMS {rail["ac_rms_mv"]:.7g} mV'
            if rail["gaps"]:
                gap = max(rail["gaps"],key=lambda g:g["duration_s"])
                details += (f'<br>采样间隔超限 {len(rail["gaps"])} 处，时间积分暂停，'
                            f'最长缺口 {gap["start_s"]:.7g} 至 {gap["end_s"]:.7g} s')
            else:
                details += (f'<br>分段线性交流 RMS {rail["time_ac_rms_mv"]:.7g} mV，'
                            f'积分时长 {rail["span_s"]:.7g} s')
            for key,label in (("below","欠压"),("above","过压")):
                event = rail.get("excursions",{}).get(key)
                if event:
                    details += (f'<br>{label}门限 {event["threshold_v"]:.7g} V，观测 {event["count"]} 段，'
                                f'截断 {event["clipped"]} 段')
                    if "strict" in event:
                        details += (f'，恢复门限 {event["release_v"]:.7g} V，'
                                    f'无迟滞时 {event["strict"]["count"]} 段，'
                                    f'初态未知 {len(event["unknown_starts_s"])} 处')
                    hit = event["longest"]
                    if hit:
                        details += (f'，最长观测段 {hit["start_s"]:.7g} 至 {hit["end_s"]:.7g} s，'
                                    f'持续 {hit["duration_s"]:.7g} s，越过门限 {hit["excess_mv"]:.7g} mV')
                    check = rail["checks"].get(key+"_s")
                    if check:
                        verdict = "超限" if check["observed_over"] else "证据不足" if check["margin"] is None else "满足"
                        details += f'，单次上限 {check["limit"]:.7g} s（{verdict}）'
            reset = rail.get("reset")
            if reset:
                details += (f'<br>理想复位模型，去毛刺 {reset["sense_delay_s"]:.7g} s，'
                            f'恢复保持 {reset["reset_hold_s"]:.7g} s')
                if reset["count"] is not None:
                    details += (f'，过滤 {len(reset["filtered"])} 段，复位 {reset["count"]} 次，'
                                f'最长观测 {reset["longest_s"]:.7g} s')
                if reset.get("reason"):
                    details += "，" + {"qualification_pending":"触发尚未确认",
                                     "release_pending":"记录结束时尚未释放",
                                     "gap_or_unknown_start":"断档或初态未知，暂停推算"}[reset["reason"]]
                if "reset_s" in rail["checks"]:
                    check = rail["checks"]["reset_s"]
                    verdict = "超限" if check["observed_over"] else "证据不足" if check["margin"] is None else "满足"
                    details += f'，复位上限 {check["limit"]:.7g} s（{verdict}）'
            pin = rail.get("reset_pin")
            if pin:
                label = {"extra":"脉冲偏多","missing":"脉冲偏少","outside":"边沿偏差超限",
                         "within":"边沿偏差满足","both_idle":"双方均无脉冲，未评估边沿",
                         "width_only":"仅检查引脚脉宽","unconfirmed":"证据不足"}[pin["status"]]
                details += f'<br>{cell(pin["column"])} {label}，观测 {pin["measured"]["count"]} 段'
                if pin.get("reason") == "ambiguous_threshold":
                    details += f'，门限交越不明确 {pin["at_s"]:.7g} s'
                for name,width in pin.get("widths",{}).items():
                    limit = "下限" if name=="min" else "上限"
                    verdict = {"outside":"超限","within":"满足","unconfirmed":"证据不足"}[width["status"]]
                    details += f'<br>引脚脉宽{limit} {width["limit_s"]:.7g} s（{verdict}）'
                    hit = width["worst"]
                    if hit:
                        bound = "至少 " if hit["lower_bound"] else ""
                        details += (f'，第 {hit["index"]+1} 段始于 {hit["start_s"]:.7g} s，'
                                    f'持续 {bound}{hit["duration_s"]:.7g} s')
                if pin["worst"]:
                    hit = pin["worst"]
                    edge = "生效" if hit["edge"]=="assert" else "释放"
                    details += (f'<br>最差第 {hit["index"]+1} 次{edge}沿，预测 {hit["predicted_s"]:.7g} s，'
                                f'观测 {hit["measured_s"]:.7g} s，偏差 {hit["delta_s"]:+.7g} s，'
                                f'容差 ±{pin["tolerance_s"]:.7g} s')
        if spec.get("tool") == "spi" and row.get("data",{}).get("criteria"):
            spi = row["data"]
            details += (f'<br>SPI 模式 {spi["criteria"]["mode"]}，检查 {spi["checked"]} 个数据位，'
                        f'超限 {spi["failed"]} 位，记录问题 {len(spi["issues"])} 处')
            if spi.get("capture_complete") is False:
                details += f'<br>采集不完整，保留 {len(spi["frames"])} 个完整片选窗口'
                for issue in spi["issues"][:3]:
                    if "at_ns" in issue:
                        where = f'{issue["at_ns"]:.7g}'
                        if "end_ns" in issue:
                            where += f' 至 {issue["end_ns"]:.7g}'
                        details += f'<br>{cell(issue["reason"])}  {where} ns'
            audit = spi.get("expectation")
            if audit:
                observed = audit["observed_frames"]
                count = "未知" if observed is None else str(observed)
                label = {"count_mismatch":"帧数不符，未逐位比对", "bit_mismatch":"数据不符",
                         "unconfirmed":"证据不足", "match":"符合预期"}[audit["status"]]
                details += (f'<br>序列{label}，预期 {audit["expected_frames"]} 帧，实测 {count} 帧，'
                            f'核对 {audit["checked"]}/{audit["required"]} 位，差异 {len(audit["mismatches"])} 位')
                if audit["mismatches"]:
                    hit = audit["mismatches"][0]
                    details += (f'<br>首处差异在 {cell(hit["lane"])} 第 {hit["frame"]+1} 帧'
                                f'第 {hit["index"]+1} 位，{hit["at_ns"]:.7g} ns，'
                                f'预期 {hit["expected"]}，实测 {hit["observed"]}')
            for key,label in (("cs_setup","片选建立"),("cs_hold","片选保持"),("cs_inactive","片选空闲"),
                              ("clock_high","时钟高电平"),("clock_low","时钟低电平"),("period","采样周期")):
                timing = spi.get("timing",{}).get(key)
                if timing:
                    hit = timing["worst"]
                    if hit:
                        details += (f'<br>{label}超限 {timing["failed"]}/{timing["checked"]}，'
                                    f'最差裕量 {hit["margin_ns"]:.7g} ns，第 {hit["frame"]+1} 帧'
                                    f'（{hit["start_ns"]:.7g} 至 {hit["end_ns"]:.7g} ns）')
                    else:
                        details += f'<br>{label}无完整测量区间'
            for key,label in (("worst_setup","建立"),("worst_hold","保持")):
                hit = spi[key]
                if hit:
                    details += (f'<br>最差{label}时间在 {cell(hit["lane"])} 第 {hit["frame"]+1} 帧'
                                f'第 {hit["index"]+1} 位，采样 {hit["at_ns"]:.7g} ns')
        if spec.get("tool") == "i2c" and row.get("data", {}).get("decode"):
            decoded = row["data"]["decode"]
            details += (f'<br>完整事务 {decoded["transaction_count"]} 个，解码中断 {decoded["interruptions"]} 次'
                        f'<br>NACK 地址 {decoded["address_nacks"]} 次，写数据 {decoded["write_nacks"]} 次，'
                        f'读数据 {decoded["read_nacks"]} 次')
            for transfer in decoded["transactions"][:3]:
                parts = transfer["segments"]
                summary = [f'0x{x["address"]:02X} {"读" if x["direction"] == "read" else "写"} '
                           f'{len(x["data"])} B' + ("" if x["address_ack"] else " 地址 NACK")
                           for x in parts[:8]]
                details += "<br>" + " → ".join(summary) + (" …" if len(parts) > 8 else "")
        if spec.get("tool") == "i2c" and row.get("data", {}).get("expectation"):
            audit = row["data"]["expectation"]
            details += (f'<br>事务比对 {audit["compared_count"]}/{audit["expected_count"]}，'
                        f'差异 {audit["mismatches"]} 处')
            for issue in audit["issues"][:3]:
                where = f'事务 {issue["transaction"]}'
                if "segment" in issue:
                    where += f' 段 {issue["segment"]}'
                if "byte" in issue:
                    where += f' 字节 {issue["byte"]}'
                details += (f'<br>{where} {issue["field"]} 预期 {issue["expected"]}，'
                            f'实际 {issue["actual"]}，{issue["at_s"]:.9g} s')
                if "mask" in issue:
                    details += f'（原值 0x{issue["raw"]:02X}，掩码 0x{issue["mask"]:02X}）'
        if spec.get("tool") == "i2c" and row.get("data", {}).get("data_setup"):
            setup = row["data"]["data_setup"]
            details += (f'<br>SDA 建立时间测量 {setup["count"]} 次，'
                        f'稳定脉冲 {setup["stable_pulses"]} 个，起停候选 {setup["control_candidates"]} 个')
            if setup["worst"]:
                details += (f'<br>最短 {setup["minimum_ns"]:.6g} ns，'
                            f'裕量 {setup["worst"]["margin_ns"]:.6g} ns，'
                            f'SCL 上升起点 {setup["worst"]["scl_start_s"]:.9g} s')
        if spec.get("tool") == "i2c" and row.get("data", {}).get("data_hold"):
            hold = row["data"]["data_hold"]
            details += (f'<br>SDA 保持时间测量 {hold["count"]} 次，'
                        f'稳定区间 {hold["stable_intervals"]} 个，中断 {hold["interruptions"]} 次')
            if hold["worst"]:
                details += (f'<br>最短保持 {hold["minimum_ns"]:.6g} ns，'
                            f'裕量 {hold["worst"]["margin_ns"]:.6g} ns，'
                            f'SCL 到达低门限 {hold["worst"]["scl_low_s"]:.9g} s')
        if spec.get("tool") == "i2c" and row.get("data", {}).get("sampling"):
            sampling = row["data"]["sampling"]
            worst = sampling["worst"]
            details += (f'<br>采样缺口 {sampling["gaps"]} 处，最大间隔 {worst["gap_ns"]:g} ns'
                        f'（限值 {sampling["limit_ns"]:g} ns，结束于 CSV 第 {worst["end_line"]} 行）')
        if spec.get("tool") == "iq_sweep" and row.get("data"):
            fit = row["data"]
            details += f'<br>已判定 {fit["verified_count"]}/{len(fit["criteria"]["offsets_hz"])} 个频点'
            if fit["worst"]:
                details += (f'<br>最小裕量位于 {fit["worst"]["offset_hz"]:+g} Hz，'
                            f'{fit["worst"]["margin_pct"]:.5g} 个百分点')
            for key, label in (("failed_hz", "超限"), ("missing_hz", "缺测"), ("unconfirmed_hz", "待复核")):
                if fit[key]:
                    details += f'<br>{label}（Hz）' + "、".join(map(frequency_label, fit[key][:8]))
        if spec.get("tool") == "iq_balance" and row.get("data"):
            fit = row["data"]
            if fit.get("correction"):
                details += f'<br>校正矩阵条件数 {fit["correction"]["condition"]:.5g}'
                fit = fit["after"]
            if "upper_pct" in fit:
                details += (f'<br>镜像幅度比 {fit["lower_pct"]:.5g}% 至 {fit["upper_pct"]:.5g}%'
                            f'，上限 {fit["limit_pct"]:.5g}%')
            if fit["reasons"]:
                details += "<br>待复核 " + "、".join(fit["reasons"])
        if spec.get("tool") in ("iq", "iq_balance") and row.get("data", {}).get("sigmf", {}).get("rail_samples"):
            details += f'<br>整数码触及量程端点 {row["data"]["sigmf"]["rail_samples"]} 个样点'
        if spec.get("tool") == "spectrum" and row.get("incomplete") and "data" in row:
            span = row["data"]["occupied"]
            if any(r["zero_power"] for r in [row["data"]["main"], *row["data"]["adjacent"].values()]):
                details += "<br>零功率信道无法计算有限功率比"
            details += f'<br>频谱缺口 {len(span["gaps_hz"])} 段，过宽频格 {len(span["coarse_bins_hz"])} 个'
        if spec.get("tool") == "prescan" and row.get("data", {}).get("uncertainty"):
            budget = row["data"]["uncertainty"]
            details += (f'<br>余量区间 k={cell(budget["k"])}，明确超限 {budget["over"]} 点，'
                        f'跨界 {len(budget["uncertain_hz"])} 点，预算缺失 {len(budget["missing"])} 点')
        if spec.get("tool") == "prescan" and row.get("data", {}).get("attenuation"):
            issues = Counter(p["reason"] for p in row["data"]["attenuation"]["issues"])
            details += (f'<br>衰减复扫变化过大 {issues["attenuation_shift"]} 点，'
                        f'缺测 {issues["attenuation_missing"]} 点，设置不符 {issues["attenuation_settings"]} 点')
            if issues["attenuation_floor"]:
                details += f'，噪底缺测或余量不足 {issues["attenuation_floor"]} 点'
            for stage,meta in row["data"]["attenuation"].get("floors",{}).items():
                name = "原扫" if stage == "base_floor" else "复扫"
                counts = Counter(p["reason"] for p in meta["issues"])
                details += (f'<br>{name}噪底 {cell(meta["file"])}，缺测 {counts["floor_missing"]} 点，'
                            f'设置不符 {counts["floor_settings"]} 点')
        if spec.get("tool") == "prescan" and row.get("data", {}).get("ambient"):
            ambient = row["data"]["ambient"]
            issues = Counter(p["reason"] for p in ambient["issues"])
            details += (f'<br>背景余量不足 {issues["ambient_high"]} 点，'
                        f'缺测 {issues["ambient_missing"]} 点，设置不符 {issues["ambient_settings"]} 点')
            if not ambient["receiver_checked"]:
                details += "（未核对逐点设置）"
        if spec.get("tool") == "prescan" and row.get("data", {}).get("receiver_rejected"):
            rejected = row["data"]["receiver_rejected"]
            invalid = row["data"].get("invalid_status_hz",[])
            if invalid:
                details += f"<br>接收机拒收 {rejected} 点，其中状态异常或缺失 {len(invalid)} 点"
            else:
                details += f"<br>接收机设置不符 {rejected} 点"
        if spec.get("tool") == "staircase" and "data" in row:
            data = row["data"]
            details += f'<br>方向差超限 {len(data["failed"])} 处，待复测 {len(data["unconfirmed"])} 处'
            if data.get("plan_audit"):
                audit = data["plan_audit"]
                accepted = sum(audit["accepted_steps"].values())
                details += f'<br>符合计划 {accepted}/{2*len(audit["criteria"]["levels_v"])} 阶，偏差记录 {len(audit["issues"])} 条'
                if audit.get("pin"):
                    pin = audit["pin"]
                    details += (f'<br>引脚窗口 {pin["windows"]} 个，越界 {pin["outside_windows"]} 个，'
                                f'覆盖不足 {pin["incomplete_windows"]} 个')
                timing = audit.get("timing")
                if timing is None:
                    details += "<br>未核对采集时序"
                elif timing["min_wait_s"] is None:
                    details += "<br>缺少采集时间戳"
                else:
                    details += (f'<br>最短等待 {timing["min_wait_s"]:g} s，'
                                f'核对 {timing["intervals"]} 个间隔，时序不符 {timing["rejected_steps"]} 阶')
            if data.get("statistics"):
                stat = data["statistics"]
                details += (f'<br>整轮置信度 {stat["confidence"] * 100:g}%，'
                            f'全票一致时至少 {stat["min_unanimous_samples"]} 次/阶')
        if spec.get("tool") == "coupon" and "data" in row:
            coupons = row["data"]["coupons"]
            overlap = [key for key, c in coupons.items() if c.get("reason") == "uncertainty_overlap"]
            missing = sum(c["status"] == "partial" for c in coupons.values()) - len(overlap)
            if overlap:
                details += f"<br>不确定度跨界 {len(overlap)} 张，" + "、".join(overlap[:4])
            if missing:
                details += f"<br>波形覆盖不足 {missing} 张"
        if spec.get("tool") == "choke" and row.get("data", {}).get("skipped"):
            skipped = row["data"]["skipped"]
            preview = "、".join(f'{r["hz"]:.9g} Hz ({r["reason"]})' for r in skipped[:4])
            details += f"<br>跳过 {len(skipped)} 点，{preview}" + ("…" if len(skipped) > 4 else "")
        if "sweep" in spec and "coverage" in row:
            v = row["coverage"]
            if spec["tool"] == "osl":
                details += f'<br>校准有效频点 {v["direct_count"]}/{len(row["data"]["points"])}'
            else:
                details += f'<br>原始频点 {v["direct_count"]}/{v["samples"]}'
            if v["missing_hz"]:
                missing_label = "缺少有效校准 " if spec["tool"] == "osl" else "缺少 "
                details += "<br>" + missing_label + "、".join(f"{frequency_label(hz)} Hz" for hz in v["missing_hz"][:4])
                if len(v["missing_hz"]) > 4:
                    details += f' 等 {len(v["missing_hz"])} 点'
            if v["excess_gaps"]:
                gap = v["excess_gaps"][0]
                details += f'<br>间隔过大 {len(v["excess_gaps"])} 处，首段 {frequency_label(gap[0])}–{frequency_label(gap[1])} Hz'
            if v["too_few"]:
                details += "<br>原始频点不足两个，无法检查间隔"
        label = LABELS[row["status"]]
        if row["status"] == "outside" and row["incomplete"]:
            label += "，仍有待判定项" if spec.get("tool") == "coupon" else "，覆盖不全"
        fields = [spec["id"], spec.get("name", spec.get("tool")), spec.get("evidence", "未标明"),
                  label, details, spec.get("source", "未提供")]
        lines.append("| " + " | ".join(map(cell, fields)) + " |")
    lines += ["", "结果仅适用于所列数据、模型和判据。完整参数、工具输出和异常见同名 JSON。", ""]
    return "\n".join(lines)


def save(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staging = Path(tmp) / "report"
        staging.write_text(content, encoding="utf-8")
        staging.replace(path)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("--out", type=Path, required=True, help="Output prefix for .md and .json")
    p.add_argument("-j","--jobs",type=int,default=1,help="Maximum concurrent checks (default: 1)")
    p.add_argument("--timeout", type=float, metavar="SECONDS",
                   help="Default time limit per check, overridden by timeout_s in the plan")
    p.add_argument("--progress",action="store_true",help="Write per-check JSON events to stderr")
    p.add_argument("--only", action="append", default=[], metavar="ID",
                   help="Run a check and its inputs (repeatable)")
    p.add_argument("--rerun-from", type=Path, metavar="REPORT",
                   help="Also rerun outstanding checks from a previous project JSON report")
    a = p.parse_args()
    md, raw = (Path(str(a.out)+suffix) for suffix in (".md", ".json"))
    try:
        if a.plan.resolve() in (md.resolve(), raw.resolve()):
            p.error("Choose a different report prefix to preserve the plan")
        plan = json.loads(a.plan.read_text(encoding="utf-8-sig"))
        checks = plan["checks"]
        ids = [item["id"] for item in checks]
        if not ids or not all(isinstance(i, str) and i.strip() for i in ids) or len(set(ids)) != len(ids):
            p.error("Expected a nonempty list of checks with distinct string IDs")
        if a.rerun_from and a.rerun_from.resolve() in (md.resolve(), raw.resolve()):
            p.error("Choose a different report prefix to preserve the previous report")
        checks, scope = select_checks(checks, a.only, a.rerun_from)
        results = run_plan(checks, a.plan.resolve().parent, a.jobs, a.progress, a.timeout)
        counts = Counter(row["status"] for row in results)
        report = dict(title=plan.get("title", a.plan.stem), utc=datetime.now(timezone.utc).isoformat(),
                      counts=counts, results=results)
        if scope:
            report["scope"] = scope
        save(raw, json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)+"\n")
        save(md, markdown(report))
        print(json.dumps(counts))
        if counts["error"]:
            return 2
        if counts["outside"]:
            return 1
        return 3 if counts["incomplete"] or counts["unrated"] else 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Verification cancelled",file=sys.stderr)
        raise SystemExit(130)
