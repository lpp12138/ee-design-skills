"""Run each skill's unittest suite in its own interpreter and combine the results."""
from contextlib import redirect_stdout
import json
from pathlib import Path
import subprocess
import sys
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


def run(folders, log=None):
    log = sys.stderr if log is None else log
    suites = {}
    for name, folder in folders.items():
        print(f"Testing {name}", file=log, flush=True)
        start = time.monotonic()
        try:
            proc = subprocess.run([sys.executable, "-B", Path(__file__).resolve(), folder],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=log, text=True)
            row = json.loads(proc.stdout)
            if proc.returncode != int(row["status"] != "passed"):
                raise ValueError(f"Inconsistent suite exit {proc.returncode}")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"{name}: {exc}", file=log)
            row = dict(status="failed", error=str(exc), tests=0, skipped=[])
        row["seconds"] = round(time.monotonic()-start, 3)
        suites[name] = row
    failed = [name for name, row in suites.items() if row["status"] != "passed"]
    return dict(status="failed" if failed else "passed", suites=suites, failed_suites=failed,
                tests=sum(row["tests"] for row in suites.values()),
                skipped=sum(len(row["skipped"]) for row in suites.values()))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        report = suite_result(Path(sys.argv[1]))
    else:
        folders = {"examples": ROOT, "tools": ROOT/"tools"}
        folders.update({folder.name: folder for folder in sorted(ROOT.glob("ee-*")) if folder.is_dir()})
        report = run(folders)
    print(json.dumps(report))
    sys.exit(int(report["status"] != "passed"))
