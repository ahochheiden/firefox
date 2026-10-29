from unittest import mock

import mozunit
import pytest
from mozlint.result import ResultSummary

LINTER = "clippy"

BUILD_FINISHED_OK = 'Compiling foo\n{"reason":"build-finished","success":true}\n'
BUILD_FINISHED_FAILED = '{"reason":"build-finished","success":false}\n'


def _lint_crate(tmpdir, stdout, config=None, files=None, fix=False):
    import os

    import clippy

    root = str(tmpdir)
    captured = {}

    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["env"] = kwargs.get("env") or {}
        return mock.Mock(returncode=0, stdout=stdout, stderr="")

    metadata = {
        "packages": [
            {
                "id": name,
                "name": name,
                "manifest_path": os.path.join(root, name, "Cargo.toml"),
            }
            for name in ("crate", "other", "root")
        ],
        "resolve": {"nodes": [], "root": "root"},
        "workspace_root": root,
    }
    included = [os.path.join(root, name, "lib.rs") for name in ("crate", "other")]
    with mock.patch.object(
        clippy.subprocess, "run", side_effect=fake_run
    ), mock.patch.object(
        clippy,
        "expand_exclusions",
        side_effect=lambda paths, *_: (
            (files or included[:1]) if paths == [root] else included
        ),
    ), mock.patch.object(
        clippy, "cargo_metadata", return_value=metadata
    ), mock.patch.object(
        clippy, "built_packages", return_value={"crate", "other"}
    ), mock.patch.object(ResultSummary, "root", root):
        results = clippy.lint(
            [root],
            {"name": "clippy", "include": ["crate"], **(config or {})},
            mock.MagicMock(),
            root,
            fix=fix,
            topobjdir=os.path.join(root, "obj"),
        )
    return results, captured


def test_invocation_selects_packages(tmpdir):
    _, captured = _lint_crate(tmpdir, BUILD_FINISHED_OK)

    assert captured["args"][4:] == [
        "clippy",
        "--",
        "-p",
        "crate",
        "-p",
        "other",
        "-p",
        "root",
        "--bins",
        "--no-deps",
        "--keep-going",
        "--message-format=json",
        "--",
        "--cap-lints",
        "warn",
    ]


def test_invocation_fix_selects_linted_packages(tmpdir):
    _, captured = _lint_crate(tmpdir, BUILD_FINISHED_OK, fix=True)

    assert captured["args"][4:] == [
        "clippy",
        "--",
        "-p",
        "crate",
        "-p",
        "root",
        "--fix",
        "--allow-no-vcs",
        "--allow-dirty",
        "--bins",
        "--no-deps",
        "--keep-going",
        "--message-format=json",
        "--",
        "--cap-lints",
        "warn",
    ]


def test_invocation_fix_rechecks_other_selections(tmpdir):
    import os
    import re

    def rustflags(package):
        _, captured = _lint_crate(
            tmpdir,
            BUILD_FINISHED_OK,
            files=[os.path.join(str(tmpdir), package, "lib.rs")],
            fix=True,
        )
        return captured["env"]["extra_rustflags"]

    flags = re.compile(r"--cap-lints warn --cfg=mach_clippy_fix_[0-9a-f]{8}")
    assert flags.fullmatch(rustflags("crate"))
    assert flags.fullmatch(rustflags("other"))
    assert rustflags("crate") == rustflags("crate")
    assert rustflags("crate") != rustflags("other")


def test_invocation_skips_unbuilt_paths(tmpdir):
    import os

    _, captured = _lint_crate(
        tmpdir,
        BUILD_FINISHED_OK,
        files=[os.path.join(str(tmpdir), "unbuilt", "lib.rs")],
    )

    assert captured == {}


def test_cargo_metadata(tmpdir):
    import clippy

    def run_with(stdout):
        with mock.patch.object(
            clippy.subprocess, "run", return_value=mock.Mock(stdout=stdout, stderr="")
        ):
            return clippy.cargo_metadata(mock.MagicMock(), str(tmpdir))

    assert run_with('Compiling foo\n{"packages": []}\n') == {"packages": []}
    with pytest.raises(RuntimeError, match="Failed to read the cargo metadata"):
        run_with("error: no such command\n")


def test_invocation_keeps_going_and_caps_lints(tmpdir):
    """The clippy invocation inherits MOZ_RUST_DEFAULT_FLAGS and therefore
    `-Dwarnings`, which would promote any clippy warning to a hard error and
    stop cargo at the first offending crate. Make sure mozlint caps the lints
    at warn level via extra_rustflags and clippy-driver's own arguments, and
    asks cargo to --keep-going so a single failing crate cannot hide warnings
    in everything downstream.
    """
    config = {"warn": ["needless_return", "items_after_statements"], "deny": []}
    _, captured = _lint_crate(tmpdir, BUILD_FINISHED_OK, config=config)

    assert "--keep-going" in captured["args"], (
        "expected cargo to run with --keep-going so one failing crate doesn't "
        "skip lint coverage of the rest of the workspace; got args={!r}".format(
            captured["args"]
        )
    )

    assert captured["env"]["extra_rustflags"] == "--cap-lints warn"
    assert captured["args"][captured["args"].index("--", 6) :] == [
        "--",
        "--cap-lints",
        "warn",
        "-W",
        "clippy::needless_return",
        "-W",
        "clippy::items_after_statements",
    ]


def test_deny_reports_errors(tmpdir):
    root = str(tmpdir)
    stdout = _warning(root, "crate/lib.rs", 1) + "\n" + BUILD_FINISHED_OK

    results, _ = _lint_crate(tmpdir, stdout, config={"deny": ["needless_return"]})
    assert [r.level for r in results["results"]] == ["error"]

    results, _ = _lint_crate(tmpdir, stdout, config={"deny": ["other_lint"]})
    assert [r.level for r in results["results"]] == ["warning"]


def test_deny_rejects_groups():
    import clippy

    assert list(clippy.CLIPPY_GROUPS) == sorted(clippy.CLIPPY_GROUPS)
    with pytest.raises(ValueError, match="`correctness` is a lint group"):
        clippy.get_clippy_driver_flags({"deny": ["correctness"]})


def test_driver_flags_warn_allow_deny_ordering():
    """get_clippy_driver_flags must emit warn lints as `-W`, allow lints as
    `-A` and deny lints as `-D`, in that order. The allows have to come after
    the warns so that opting out of an individual lint pulled in by a warned
    lint group (e.g. clippy::pedantic) actually wins, since for a given lint
    the rightmost flag is the one clippy honours.
    """
    import clippy

    config = {
        "warn": ["all", "pedantic", "use_self"],
        "allow": ["doc_markdown", "missing_errors_doc"],
        "deny": ["needless_return"],
    }
    flags = clippy.get_clippy_driver_flags(config)

    assert flags == [
        "-W",
        "clippy::all",
        "-W",
        "clippy::pedantic",
        "-W",
        "clippy::use_self",
        "-A",
        "clippy::doc_markdown",
        "-A",
        "clippy::missing_errors_doc",
        "-D",
        "clippy::needless_return",
    ]

    # Every allow must come after every warn so the opt-out takes effect.
    last_warn = max(i for i, f in enumerate(flags) if f == "-W")
    first_allow = min(i for i, f in enumerate(flags) if f == "-A")
    assert first_allow > last_warn


def test_driver_flags_default_when_lists_absent():
    """A config without warn/allow/deny keys yields no driver flags rather
    than raising."""
    import clippy

    assert clippy.get_clippy_driver_flags({}) == []


def test_fixed_counter_uses_build_finished_message(tmpdir):
    """The --fix bookkeeping reads cargo's build-finished message rather than
    the exit code mach swallows."""
    import clippy

    def run_with(stdout):
        results = {"results": [], "fixed": 0}
        with mock.patch.object(
            clippy.subprocess,
            "run",
            return_value=mock.Mock(returncode=0, stdout=stdout, stderr=""),
        ):
            clippy.run_clippy(
                ["clippy"],
                None,
                {},
                mock.MagicMock(),
                True,
                str(tmpdir),
                str(tmpdir),
                results,
            )
        return results["fixed"]

    assert run_with(BUILD_FINISHED_OK) == 1
    with pytest.raises(RuntimeError, match="cargo failed to build the selected"):
        run_with(BUILD_FINISHED_FAILED)


def _logged_build_failure(tmpdir, stdout, stderr):
    import clippy

    log = mock.MagicMock()
    with mock.patch.object(
        clippy.subprocess,
        "run",
        return_value=mock.Mock(returncode=101, stdout=stdout, stderr=stderr),
    ):
        with pytest.raises(RuntimeError):
            clippy.run_clippy(
                ["clippy"],
                None,
                {},
                log,
                False,
                str(tmpdir),
                str(tmpdir),
                {"results": [], "fixed": 0},
            )
    return [c.args[0] for c in log.error.call_args_list]


def test_build_failure_logs_the_errors(tmpdir):
    import json

    error = {
        "reason": "compiler-message",
        "target": {"src_path": "/vendor/lib.rs"},
        "message": {
            "level": "error",
            "code": {"code": "E0602"},
            "spans": [],
            "message": "unknown lint",
            "rendered": "error[E0602]: unknown lint",
        },
    }

    assert _logged_build_failure(
        tmpdir,
        json.dumps(error) + "\n" + BUILD_FINISHED_FAILED,
        "warning: unused\nerror: could not compile `vendor`\n",
    ) == [
        "error: could not compile `vendor`",
        "error[E0602]: unknown lint",
    ]


def test_build_failure_logs_the_output(tmpdir):
    assert _logged_build_failure(tmpdir, "clippy-driver was not found\n", "") == [
        "clippy-driver was not found"
    ]


def _warning(root, file_name, line, label_file=None):
    import json
    import os

    def span(file_name, line, is_primary):
        return {
            "file_name": file_name,
            "line_start": line,
            "line_end": line,
            "column_start": 1,
            "is_primary": is_primary,
        }

    spans = [span(file_name, line, True)]
    if label_file:
        spans.insert(0, span(label_file, 9, False))
    return json.dumps({
        "reason": "compiler-message",
        "target": {"src_path": os.path.join(root, "crate", "lib.rs")},
        "message": {
            "level": "warning",
            "code": {"code": "clippy::needless_return"},
            "spans": spans,
            "message": "unneeded `return` statement",
            "rendered": "warning: unneeded `return` statement",
        },
    })


def test_matches_paths_across_separators(tmpdir):
    import os

    import mozpack.path as mozpath

    root = str(tmpdir)
    results, _ = _lint_crate(
        tmpdir,
        _warning(root, "crate/lib.rs", 1) + "\n" + BUILD_FINISHED_OK,
        files=[mozpath.normsep(os.path.join(root, "crate")) + os.sep + "lib.rs"],
    )

    assert [r.lineno for r in results["results"]] == [1]


def test_matches_paths_by_span(tmpdir):
    import os

    root = str(tmpdir)
    results, _ = _lint_crate(
        tmpdir,
        "\n".join([
            _warning(root, "crate/linted.rs", 1),
            _warning(root, "crate/lib.rs", 2),
            _warning(root, "crate/linted.rs", 3, label_file="crate/lib.rs"),
            BUILD_FINISHED_OK,
        ]),
        files=[os.path.join(root, "crate", "linted.rs")],
    )

    assert [r.lineno for r in results["results"]] == [1, 3]


def test_reports_duplicates_once(tmpdir):
    root = str(tmpdir)
    results, _ = _lint_crate(
        tmpdir,
        "\n".join([
            _warning(root, "crate/lib.rs", 1),
            _warning(root, "crate/lib.rs", 1, label_file="crate/lib.rs"),
            _warning(root, "crate/lib.rs", 2),
            BUILD_FINISHED_OK,
        ]),
    )

    assert [r.lineno for r in results["results"]] == [1, 2]


def _metadata(root, packages, root_package):
    import os

    return {
        "packages": [
            {
                "id": name,
                "name": name,
                "manifest_path": os.path.join(root, *path.split("/"), "Cargo.toml"),
            }
            for name, path in packages.items()
        ],
        "resolve": {"root": root_package},
    }


def test_selected_packages(tmpdir):
    import os

    import clippy

    root = str(tmpdir)
    metadata = _metadata(
        root,
        {"outer": "outer", "inner": "outer/inner", "other": "other"},
        "other",
    )
    files = [
        os.path.join(root, "outer", "src", "lib.rs"),
        os.path.join(root, "outer", "inner", "src", "lib.rs"),
        os.path.join(root, "unbuilt", "lib.rs"),
    ]

    assert clippy.selected_packages(files, metadata, {"outer", "inner", "other"}) == [
        "inner",
        "other",
        "outer",
    ]


def test_selected_packages_empty(tmpdir):
    import os

    import clippy

    root = str(tmpdir)
    metadata = _metadata(root, {"unbuilt": "unbuilt"}, "unbuilt")

    assert (
        clippy.selected_packages(
            [os.path.join(root, "unbuilt", "lib.rs")], metadata, set()
        )
        == []
    )


if __name__ == "__main__":
    mozunit.main()
