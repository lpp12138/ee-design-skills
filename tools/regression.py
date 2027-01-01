"""Run each skill's unittest suite in its own interpreter and combine the results."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


def suite_result(folder):
    # Keep stdout available for the machine-readable summary even when tests print.
    with redirect_stdout(sys.stderr):
        suite = unittest.TestLoader().discover(str(folder), pattern="test.py" if folder == ROOT else "test_*.py")
        result = unittest.TextTestRunner().run(suite)
    return dict(status="passed" if result.wasSuccessful() and result.testsRun else "failed",
                tests=result.testsRun, failures=[t.id() for t, _ in result.failures],
                errors=[t.id() for t, _ in result.errors],
                skipped=[dict(test=t.id(), reason=why) for t, why in result.skipped],
                expected_failures=[t.id() for t, _ in result.expectedFailures],
                unexpected_successes=[t.id() for t in result.unexpectedSuccesses])


def run(folders, log=None, jobs=1):
    if jobs < 1 or not folders:
        raise ValueError("Require positive jobs and at least one suite")
    jobs = min(jobs, len(folders))
    started = time.monotonic()
    lock = Lock()
    log = sys.stderr if log is None else log

    def run_one(name):
        folder = folders[name]
        with lock:
            print(f"Testing {name}", file=log, flush=True)
        start = time.monotonic()
        try:
            proc = subprocess.run([sys.executable, "-B", Path(__file__).resolve(), folder],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=log if jobs == 1 else subprocess.PIPE, text=True)
            if jobs > 1:
                with lock:
                    print(f"Results for {name}\n{proc.stderr}", file=log, flush=True)
            row = json.loads(proc.stdout)
            if proc.returncode != int(row["status"] != "passed"):
                raise ValueError(f"Inconsistent suite exit {proc.returncode}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            with lock:
                print(f"{name}: {exc}", file=log)
            row = dict(status="failed", error=str(exc), tests=0, skipped=[])
        row["seconds"] = round(time.monotonic()-start, 3)
        return row

    if jobs == 1:
        suites = {name: run_one(name) for name in folders}
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            suites = dict(zip(folders, pool.map(run_one, folders)))
    failed = [name for name, row in suites.items() if row["status"] != "passed"]
    return dict(status="failed" if failed else "passed", suites=suites, failed_suites=failed,
                jobs=jobs, wall_seconds=round(time.monotonic()-started, 3),
                tests=sum(row["tests"] for row in suites.values()),
                skipped=sum(len(row["skipped"]) for row in suites.values()))


if __name__ == "__main__":
    if len(sys.argv) == 2 and not sys.argv[1].startswith("-"):
        report = suite_result(Path(sys.argv[1]))
    else:
        folders = {"examples": ROOT, "tools": ROOT/"tools"}
        folders.update({folder.name: folder for folder in sorted(ROOT.glob("ee-*")) if folder.is_dir()})
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--jobs", type=int, default=os.environ.get("TEST_JOBS", "1"))
        parser.add_argument("--suite", action="append", choices=folders)
        args = parser.parse_args()
        if args.jobs < 1:
            parser.error("--jobs or TEST_JOBS must be positive")
        if args.suite:
            folders = {name: folders[name] for name in args.suite}
        report = run(folders, jobs=args.jobs)
    print(json.dumps(report))
    sys.exit(int(report["status"] != "passed"))
