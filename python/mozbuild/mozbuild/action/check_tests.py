# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import argparse
import os
import subprocess
import sys

import buildconfig
import mozpack.path as mozpath
from mozfile import json


def _single_job(environ):
    return not any(
        word.startswith("--jobserver") or word == "-j"
        for word in environ.get("MAKEFLAGS", "").split()
    )


def run_test(test):
    if missing := [
        p for p in (test["argv"][0], *test["depends"]) if not os.path.exists(p)
    ]:
        print(f"Missing check test inputs: {', '.join(missing)}", file=sys.stderr)
        return 1
    argv = test["argv"]
    if os.name == "nt" and argv[0].endswith(".sh"):
        argv = ["sh", *argv]
    if description := test["description"]:
        print(f"Running {description}", flush=True)
    try:
        status = subprocess.call(
            argv, cwd=test["cwd"], env={**os.environ, **test["env"]}
        )
    except OSError as e:
        print(f"Running {argv[0]} failed: {e}", file=sys.stderr)
        return 1
    if status:
        print(f"{' '.join(argv)} failed with status {status}", file=sys.stderr)
    return status


def run_rust_tests(spec):
    return subprocess.call(
        [
            sys.executable,
            "-m",
            "mozbuild.action.run_cargo",
            "--spec",
            spec,
            *(["--single-job"] if _single_job(os.environ) else []),
        ],
        cwd=mozpath.dirname(spec),
        close_fds=False,
    )


def check_tests(path):
    with open(path, encoding="utf-8") as fh:
        tests = json.load(fh)
    # Run as many tests as possible, even in case of one of them failing.
    statuses = [run_test(test) for test in tests["tests"]]
    statuses += [run_rust_tests(spec) for spec in tests["rust"]]
    return next((status for status in statuses if status), 0)


def main(argv):
    parser = argparse.ArgumentParser(
        description="Run the build system tests of the `check` automation step."
    )
    parser.parse_args(argv)
    return check_tests(mozpath.join(buildconfig.topobjdir, "check-tests.json"))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
