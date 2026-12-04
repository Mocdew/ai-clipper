#!/usr/bin/env python3
"""Run every unit test file (tests/test_*.py) with one command.

    python3 tests/run_tests.py                 # all unit tests
    python3 tests/run_tests.py --coverage      # plus a coverage report for scripts/clipper
    python3 tests/run_tests.py tests/test_core_util.py tests/test_tighten.py

Use the Clipsmith venv's python (see CONTRIBUTING.md). With pytest installed
(scripts/requirements-dev.txt) the files run through pytest in one go; without it, each
file runs on its own as a plain script, so no extra installs are needed. New test files are
picked up automatically. The end-to-end test (tests/e2e_test.py) is separate.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
SOURCE = ROOT / "scripts" / "clipper"


def have(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def run(cmd: list[str], env: dict | None = None) -> int:
    return subprocess.run(cmd, cwd=ROOT, env=env).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Clipsmith's unit tests.")
    ap.add_argument("files", nargs="*", help="test files to run (default: tests/test_*.py)")
    ap.add_argument("--coverage", action="store_true", help="measure coverage of scripts/clipper (needs coverage)")
    ap.add_argument("--no-pytest", action="store_true", help="run each file as a plain script even if pytest is installed")
    a = ap.parse_args()

    files = [Path(f).resolve() for f in a.files] or sorted(TESTS.glob("test_*.py"))
    if not files:
        print("No test files found.")
        return 1
    if a.coverage and not have("coverage"):
        print("--coverage needs the coverage package: python -m pip install -r scripts/requirements-dev.txt")
        return 2
    rel = [str(f.relative_to(ROOT)) if f.is_relative_to(ROOT) else str(f) for f in files]
    cov = [sys.executable, "-m", "coverage"]
    cov_run = [*cov, "run", "--parallel-mode", f"--source={SOURCE}", f"--data-file={ROOT / '.coverage'}"]
    if a.coverage:
        run([*cov, "erase", f"--data-file={ROOT / '.coverage'}"])

    t0 = time.time()
    if have("pytest") and not a.no_pytest:
        print(f"Running {len(files)} test file(s) with pytest", flush=True)
        code = run([*(cov_run if a.coverage else [sys.executable]), "-m", "pytest", "-q", *rel])
        failed = ["pytest"] if code else []
    else:
        failed = []
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        for f, name in zip(files, rel):
            text = f.read_text(encoding="utf-8")
            if "__main__" not in text:
                print(f"\n== {name}: needs pytest (it has no `if __name__ == \"__main__\"` block); "
                      "install pytest to run it: python -m pip install -r scripts/requirements-dev.txt", flush=True)
                failed.append(name)
                continue
            print(f"\n== {name}", flush=True)
            if run([*(cov_run if a.coverage else [sys.executable]), str(f)], env):
                failed.append(name)

    if a.coverage:
        run([*cov, "combine", "--quiet", f"--data-file={ROOT / '.coverage'}"])
        print("\nCoverage of scripts/clipper (no threshold, just the number):", flush=True)
        run([*cov, "report", f"--data-file={ROOT / '.coverage'}", "--skip-empty",
             "--omit=*/clipper/__init__.py"])
    took = time.time() - t0
    if failed:
        print(f"\nFAILED ({took:.0f}s): {', '.join(failed)}")
        return 1
    print(f"\nAll {len(files)} unit test file(s) passed ({took:.0f}s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
