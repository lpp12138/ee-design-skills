"""Run local regression and native engineering checks without publishing."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def jobs(instance):
    yield "host", ["make", "test"]
    yield "kicad", [sys.executable, "-B", "tools/kicad_check.py"]
    guest = []
    if instance:
        guest = ["limactl", "shell", "--workdir", "/repo", instance, "--"]
        settings = ["env", "TEST_JOBS=" + os.environ["TEST_JOBS"]] if "TEST_JOBS" in os.environ else []
        yield "linux", [*guest, *settings, "make", "test"]
    yield "openems", [*guest, "python3" if guest else sys.executable, "-B", "tools/openems_check.py"]


def execute(name, command):
    required = [command[0]]
    if name == "host":
        required.extend(["ngspice", "uv"])
    missing = [tool for tool in required if not shutil.which(tool)]
    if missing:
        return dict(status="missing", missing=missing)
    try:
        env = os.environ.copy()
        # Recursive GNU make may add directory banners to otherwise valid JSON.
        for key in ("MAKELEVEL", "MAKEFLAGS", "MFLAGS"):
            env.pop(key, None)
        proc = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, text=True, env=env)
        result = json.loads(proc.stdout)
        if name in ("host", "linux"):
            # make returns 2 for a failed recipe. Preserve the individual failures.
            result["exit_code"] = proc.returncode
            if proc.returncode:
                result["status"] = "failed"
            return result
        if {"passed": 0, "missing": 3, "failed": 1}.get(result["status"]) != proc.returncode:
            raise ValueError(f"Unexpected command status {proc.returncode}")
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return dict(status="failed", error=str(exc))


def main():
    results = {}
    for name, command in jobs(os.environ.get("VERIFY_LIMA")):
        print(f"Running {name}", file=sys.stderr, flush=True)
        result = execute(name, command)
        results[name] = result
        print(name, result["status"], file=sys.stderr, flush=True)
    states = {result["status"] for result in results.values()}
    status = "failed" if "failed" in states else "missing" if "missing" in states else "passed"
    print(json.dumps(dict(status=status, checks=results), ensure_ascii=False, indent=2))
    return {"passed": 0, "missing": 3, "failed": 1}[status]


if __name__ == "__main__":
    raise SystemExit(main())
