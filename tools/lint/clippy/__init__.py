# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

from __future__ import annotations

import bisect
import json
import os
import subprocess
import sys
import zlib

import mozpack.path as mozpath
from mozbuild.base import MozbuildObject
from mozbuild.rust_commands import built_packages
from mozlint import result
from mozlint.pathutils import expand_exclusions

CLIPPY_FIX_ARGS = ("--fix", "--allow-no-vcs")
CLIPPY_GROUPS = (
    "all",
    "cargo",
    "complexity",
    "correctness",
    "nursery",
    "pedantic",
    "perf",
    "restriction",
    "style",
    "suspicious",
)


def get_clippy_driver_flags(config):
    """Build clippy driver flags (-W/-A/-D) from the warn/allow/deny lists in
    clippy.yml. Order matters: warns (often lint groups) come first, then the
    allows that opt back out of individual lints from those groups, then the
    denys. For a given lint the rightmost flag wins."""
    flags = []
    for lint in config.get("warn", []):
        flags.extend(["-W", f"clippy::{lint}"])
    for lint in config.get("allow", []):
        flags.extend(["-A", f"clippy::{lint}"])
    for lint in config.get("deny", []):
        if lint in CLIPPY_GROUPS:
            raise ValueError(
                f"`deny` in clippy.yml takes single lints, and `{lint}` is a lint "
                "group."
            )
        flags.extend(["-D", f"clippy::{lint}"])
    return flags


def in_sorted_list(l, x):
    i = bisect.bisect_left(l, x)
    return i < len(l) and l[i] == x


def handle_clippy_msg(config, line, log, base_path, files, lint_results):
    try:
        detail = json.loads(line)
        if "message" in detail:
            p = detail["target"]["src_path"]
            detail = detail["message"]
            if "level" in detail:
                if (detail["level"] in {"error", "failure-note"}) and not detail[
                    "code"
                ]:
                    log.debug(
                        "Error outside of clippy."
                        "This means that the build failed. Therefore, skipping this"
                    )
                    log.debug(f"File = {p} / Detail = {detail}")
                    return
                # We are in a clippy warning
                if len(detail["spans"]) == 0:
                    # For some reason, at the end of the summary, we can
                    # get the following line
                    # {'rendered': 'warning: 5 warnings emitted\n\n', 'children':
                    # [], 'code': None, 'level': 'warning', 'message':
                    # '5 warnings emitted', 'spans': []}
                    # if this is the case, skip it
                    log.debug(f"Skipping the summary line {detail} for file {p}")
                    return

                l = next(
                    (s for s in detail["spans"] if s["is_primary"]), detail["spans"][0]
                )
                p = os.path.join(base_path, l["file_name"])
                if files and not in_sorted_list(files, _path_key(p)):
                    return
                line = l["line_start"]
                rule = detail["code"]["code"]
                denied = rule in (f"clippy::{lint}" for lint in config.get("deny", []))
                res = {
                    "path": p,
                    "level": "error" if denied else detail["level"],
                    "lineno": line,
                    "column": l["column_start"],
                    "message": detail["message"],
                    "hint": detail["rendered"],
                    "rule": rule,
                    "lineoffset": l["line_end"] - l["line_start"],
                }
                log.debug(f"Identified an issue in {p}:{line}")
                lint_results["results"].append(result.from_config(config, **res))

    except json.decoder.JSONDecodeError:
        # Could not parse the message.
        # It is usually cargo info like "Finished `release` profile", etc
        return


def check_clippy_ran(completed_proc, log):
    """Raise if clippy failed to execute (e.g. build environment not set up).

    Judged from the output rather than the exit code, which `mach cargo`
    swallows: once cargo has run with --message-format=json it always prints
    at least a build-finished message.
    """

    def is_valid_json(line):
        try:
            json.loads(line)
            return True
        except json.JSONDecodeError:
            return False

    has_cargo_json = any(
        is_valid_json(line) for line in completed_proc.stdout.splitlines()
    )
    if not has_cargo_json:
        output = completed_proc.stderr.strip() or completed_proc.stdout.strip()
        log.error(
            "clippy failed to execute (exit code %d):\n%s",
            completed_proc.returncode,
            output,
        )
        raise RuntimeError(
            f"Failed to run clippy (exit code {completed_proc.returncode}). "
            "Ensure the build environment is set up correctly."
        )


def build_succeeded(completed_proc):
    """Whether cargo reported a successful build in its JSON output."""
    for line in completed_proc.stdout.splitlines():
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if msg.get("reason") == "build-finished":
            return bool(msg.get("success"))
    return False


def cargo_metadata(log, root):
    completed_proc = subprocess.run(
        [sys.executable, root + "/mach", "--log-no-times", "cargo", "metadata"],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    for line in completed_proc.stdout.splitlines():
        if line.startswith("{"):
            return json.loads(line)
    log.error(completed_proc.stdout + completed_proc.stderr)
    raise RuntimeError("Failed to read the cargo metadata.")


def _path_key(path):
    return os.path.normcase(os.path.normpath(path))


def selected_packages(files, metadata, built):
    by_directory = {
        os.path.dirname(_path_key(p["manifest_path"])): p
        for p in metadata["packages"]
        if p["id"] in built
    }
    selected = set()
    for f in files:
        directory = os.path.dirname(_path_key(f))
        while directory not in by_directory:
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent
        if directory in by_directory:
            selected.add(by_directory[directory]["name"])
    if selected:
        root = metadata["resolve"]["root"]
        selected.add(next(p["name"] for p in metadata["packages"] if p["id"] == root))
    return sorted(selected)


def lint(paths, config, log, root, fix=None, **lintargs):
    lint_results = {
        "results": [],
        "fixed": 0,
    }

    files = sorted(_path_key(p) for p in expand_exclusions(paths, config, root))
    if not files:
        return lint_results
    metadata = cargo_metadata(log, root)
    topobjdir = (
        lintargs.get("topobjdir") or MozbuildObject.from_environment(cwd=root).topobjdir
    )
    built = built_packages(metadata, topobjdir)
    packages = selected_packages(files, metadata, built)
    if not packages:
        return lint_results
    if not fix:
        included = expand_exclusions(
            [mozpath.join(root, path) for path in config["include"]], config, root
        )
        packages = selected_packages(included, metadata, built)

    cargo_args = ["clippy", "--"]
    for package in packages:
        cargo_args.extend(["-p", package])
    if fix:
        cargo_args.extend([*CLIPPY_FIX_ARGS, "--allow-dirty"])
    # --keep-going lets cargo check independent crates even after one fails,
    # so a single broken crate doesn't hide warnings in everything downstream.
    cargo_args.extend(["--bins", "--no-deps", "--keep-going", "--message-format=json"])
    run_clippy(
        cargo_args,
        files,
        config,
        log,
        fix,
        root,
        metadata["workspace_root"],
        lint_results,
    )
    return lint_results


def run_clippy(cargo_args, paths, config, log, fix, root, workspace_root, lint_results):
    """
    Run `./mach cargo` with the given arguments and collect clippy's messages.

    `paths` restricts the reported messages to those files.
    """
    # Crates depend on things from the mach environment (objdir, vendored
    # sources), so we need to run `./mach cargo` instead of `cargo` directly.
    clippy_args = [sys.executable, root + "/mach", "--log-no-times", "cargo"]
    clippy_args.extend(cargo_args)
    # MOZ_RUST_DEFAULT_FLAGS sets `-Dwarnings` (warnings-as-errors), and a
    # crate can deny lints in its own source. Both promote a clippy warning to
    # a hard error, which stops cargo from checking the crates that depend on
    # the offending one. For linting we want to surface every warning across
    # every included crate, so cap every lint at warn. RUSTFLAGS do not reach
    # build scripts and proc macros, so clippy-driver gets the cap and the
    # lint levels as its own arguments.
    cap = ["--cap-lints", "warn"]
    clippy_args.extend(["--", *cap, *get_clippy_driver_flags(config)])
    rustflags = [*cap]
    if fix:
        selection = zlib.crc32(" ".join(cargo_args).encode())
        rustflags.append(f"--cfg=mach_clippy_fix_{selection:08x}")
    env = os.environ.copy()
    env["extra_rustflags"] = " ".join(rustflags)
    log.debug("Run clippy with = {}".format(" ".join(clippy_args)))
    completed_proc = subprocess.run(
        clippy_args,
        check=False,  # non-zero exit codes are not unexpected
        capture_output=True,
        text=True,
        env=env,
    )
    check_clippy_ran(completed_proc, log)
    for l in completed_proc.stdout.splitlines():
        handle_clippy_msg(config, l, log, workspace_root, paths, lint_results)
    unique = {
        (r.path, r.lineno, r.column, r.rule, r.message): r
        for r in lint_results["results"]
    }
    lint_results["results"] = list(unique.values())

    if fix and build_succeeded(completed_proc):
        lint_results["fixed"] += 1
