# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import contextlib
import functools
import os
import tempfile
import threading
import unittest
from unittest import mock

import mozpack.path as mozpath
import mozunit

from mozbuild.configure.constants import Kernel
from mozbuild.controller import building
from mozbuild.controller.building import BuildDriver


class TestMakeBuild(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.calls = []

    def tearDown(self):
        self._tmp.cleanup()

    def _driver(self, make_extra, make_status, substs, make_lines=(), process_status=0):
        statuses = iter(make_status)

        def run_make(target, **kwargs):
            self.calls.append(("make", *target, kwargs["append_env"]))
            for line in make_lines:
                kwargs["line_handler"](line)
            return next(statuses)

        driver = mock.Mock(
            topsrcdir="/src",
            topobjdir=self._tmp.name,
            substs={"GMAKE": "make", **substs},
            mozconfig={"make_extra": make_extra, "make_flags": None, "path": None},
        )
        driver.resolve_config_guess.return_value = "x86_64-pc-linux-gnu"
        driver.resolve_num_jobs.return_value = 4
        driver.run_process.side_effect = lambda args, **kwargs: (
            self.calls.append((*args, kwargs["append_env"])) or process_status
        )
        driver._run_make.side_effect = run_make
        driver._run_backend_build = functools.partial(
            BuildDriver._run_backend_build, driver
        )
        return driver

    def _run(
        self,
        make_extra=(),
        make_status=(0, 0),
        environ=None,
        makeflags="-j4",
        substs=None,
        post_status=None,
        append_env=None,
        make_lines=(),
        process_status=0,
        build=None,
    ):
        driver = self.driver = self._driver(
            list(make_extra), make_status, substs or {}, make_lines, process_status
        )
        kwargs = {}
        if post_status is not None:

            def post_steps(env):
                self.calls.append(("post-steps", env))
                return post_status

            kwargs["post_steps"] = post_steps

        self.jobserver_makes = []

        @contextlib.contextmanager
        def jobserver(jobs, make=None):
            self.jobserver_makes.append(make)
            yield makeflags

        def run(args, stdout, **kwargs):
            stdout.write("{}")
            self.calls.append((*args, kwargs["env"]))

        with mock.patch.dict(os.environ, environ or {}, clear=True), mock.patch.object(
            building, "jobserver", jobserver
        ), mock.patch.object(
            building, "make_version", return_value=(4, 4)
        ), mock.patch.object(building.subprocess, "run", side_effect=run):
            if build:
                kwargs["build"] = build
                run_build = BuildDriver._run_backend_build
            else:
                run_build = BuildDriver._run_make_build
            status = run_build(
                driver,
                line_handler=self.calls.append,
                append_env={"FOO": "1", **(append_env or {})},
                **kwargs,
            )
        calls = [call if isinstance(call, str) else call[:-1] for call in self.calls]
        return status, calls, self.calls

    def test_make_build(self):
        status, calls, _ = self._run()
        self.assertEqual(status, 0)
        self.assertEqual(calls, [("make",)])
        self.assertEqual(self.jobserver_makes, ["make"])

    def test_make_build_post_steps(self):
        status, calls, full = self._run(
            environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
            substs={"SCCACHE_VERBOSE_STATS": True, "CCACHE": "/sccache"},
            makeflags="-j4 --jobserver-auth=3,4",
            post_status=0,
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("make", "--output-sync=line"),
                ("post-steps",),
                ("/sccache", "--show-adv-stats", "--stats-format=json"),
                "===SCCACHE STATS===",
                ("/sccache", "--show-adv-stats"),
                "===================",
            ],
        )
        self.assertEqual(full[1][-1]["MAKEFLAGS"], "-j4 --jobserver-auth=3,4")

    def test_make_build_post_steps_failure(self):
        status, calls, _ = self._run(
            environ={"MOZ_AUTOMATION": "1"}, make_status=(0,), post_status=3
        )
        self.assertEqual(status, 3)
        self.assertEqual(calls, [("make", "--output-sync=line"), ("post-steps",)])

    def test_make_build_found_mozconfig(self):
        mozconfig = os.path.join(self._tmp.name, "mozconfig")
        with open(mozconfig, "w", encoding="utf-8"):
            pass
        driver = self._driver

        def with_mozconfig(*args):
            result = driver(*args)
            result.mozconfig["path"] = mozconfig
            return result

        with mock.patch.object(self, "_driver", with_mozconfig):
            _, _, full = self._run()
        self.assertEqual(full[0][-1]["FOUND_MOZCONFIG"], mozpath.normsep(mozconfig))

    def test_make_build_automation(self):
        status, calls, full = self._run(
            make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"],
            environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
            makeflags="-j4 --jobserver-auth=3,4",
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("/sccache", "--stop-server"),
                ("/sccache", "--start-server"),
                ("make", "--output-sync=line"),
                ("/sccache", "--stop-server"),
            ],
        )
        start_env = full[1][-1]
        self.assertEqual(start_env["MAKEFLAGS"], "-j4 --jobserver-auth=3,4")
        self.assertEqual(start_env["SCCACHE_LOG"], "sccache=debug")
        self.assertEqual(full[2][-1]["MAKEFLAGS"], "-j4 --jobserver-auth=3,4")
        self.assertEqual(full[2][-1]["FOO"], "1")
        self.assertEqual(
            [
                call.kwargs["ignore_children"]
                for call in self.driver.run_process.call_args_list
            ],
            [True, True, True],
        )

    def test_make_build_automation_step_actions(self):
        status, calls, _ = self._run(
            environ={"MOZ_AUTOMATION": "1"},
            append_env={
                "MOZ_AUTOMATION_BUILD_SYMBOLS": "1",
                "MOZ_AUTOMATION_UPLOAD_SYMBOLS": "1",
            },
            substs={"COMPILE_ENVIRONMENT": True, "PYTHON3": "python3"},
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("make", "--output-sync=line"),
                "BUILDSTATUS TIERS buildsymbols uploadsymbols",
                "BUILDSTATUS TIER_START buildsymbols",
                ("make", "buildsymbols"),
                "BUILDSTATUS TIER_FINISH buildsymbols",
                "BUILDSTATUS TIER_START uploadsymbols",
                ("python3", "-m", "mozbuild.action.package_symbols", "--upload"),
                "BUILDSTATUS TIER_FINISH uploadsymbols",
            ],
        )
        self.assertEqual(
            [
                (call.kwargs["cwd"], call.kwargs["ignore_children"])
                for call in self.driver.run_process.call_args_list
            ],
            [(self._tmp.name, True)],
        )

    def test_make_build_dump_symbols(self):
        for environ, append_env, expected in (
            ({"MOZ_AUTOMATION": "1"}, {"MOZ_AUTOMATION_BUILD_SYMBOLS": "1"}, "1"),
            ({"MOZ_AUTOMATION": "1"}, {"MOZ_AUTOMATION_BUILD_SYMBOLS": "0"}, None),
            ({}, {"MOZ_AUTOMATION_BUILD_SYMBOLS": "1"}, None),
        ):
            self.calls = []
            _, _, full = self._run(
                environ=environ,
                append_env=append_env,
                substs={"COMPILE_ENVIRONMENT": True, "PYTHON3": "python3"},
            )
            self.assertEqual(full[0][-1].get("MOZ_DUMP_SYMBOLS"), expected)

    def test_make_build_automation_package_tests(self):
        status, calls, _ = self._run(
            environ={"MOZ_AUTOMATION": "1"},
            append_env={"MOZ_AUTOMATION_PACKAGE_TESTS": "1"},
            substs={
                **COMPILED,
                "PYTHON3": "python3",
                "MOZ_UI_LOCALE": "de",
            },
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("make", "--output-sync=line"),
                "BUILDSTATUS TIERS package-tests",
                "BUILDSTATUS TIER_START package-tests",
                ("make", "package-tests"),
                "BUILDSTATUS TIER_FINISH package-tests",
            ],
        )

    def test_make_build_automation_package_actions(self):
        status, calls, _ = self._run(
            environ={"MOZ_AUTOMATION": "1"},
            append_env={"MOZ_AUTOMATION_PACKAGE": "1", "MOZ_AUTOMATION_UPLOAD": "1"},
            substs={
                "COMPILE_ENVIRONMENT": True,
                "PYTHON3": "python3",
                "MOZ_UI_LOCALE": "de",
            },
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("make", "--output-sync=line"),
                "BUILDSTATUS TIERS package upload",
                "BUILDSTATUS TIER_START package",
                ("make", "package"),
                "BUILDSTATUS TIER_FINISH package",
                "BUILDSTATUS TIER_START upload",
                ("python3", "-m", "mozbuild.action.package_upload", "--ab-cd=de"),
                "BUILDSTATUS TIER_FINISH upload",
            ],
        )

    def test_make_build_automation_check(self):
        status, calls, _ = self._run(
            environ={"MOZ_AUTOMATION": "1"},
            append_env={"MOZ_AUTOMATION_CHECK": "1"},
            substs={"COMPILE_ENVIRONMENT": True, "PYTHON3": "python3"},
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("make", "--output-sync=line"),
                "BUILDSTATUS TIERS check",
                "BUILDSTATUS TIER_START check",
                ("python3", "-m", "mozbuild.action.check_tests"),
                "BUILDSTATUS TIER_FINISH check",
            ],
        )

    def test_make_build_automation_step_failure(self):
        status, calls, _ = self._run(
            environ={"MOZ_AUTOMATION": "1"},
            append_env={"MOZ_AUTOMATION_CHECK": "1"},
            substs={"COMPILE_ENVIRONMENT": True, "PYTHON3": "python3"},
            process_status=2,
        )
        self.assertEqual(status, 2)
        self.assertEqual(
            calls,
            [
                ("make", "--output-sync=line"),
                "BUILDSTATUS TIERS check",
                "BUILDSTATUS TIER_START check",
                ("python3", "-m", "mozbuild.action.check_tests"),
            ],
        )

    def _backend(self, status):
        def build(env, run_make):
            self.calls.append(("backend", env))
            return status

        return build

    def test_backend_build_automation(self):
        status, calls, full = self._run(
            make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"],
            environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
            append_env={"MOZ_AUTOMATION_CHECK": "1", "MOZ_AUTOMATION_PACKAGE": "1"},
            substs={
                "COMPILE_ENVIRONMENT": True,
                "MOZ_UI_LOCALE": "de",
                "PYTHON3": "python3",
            },
            post_status=0,
            build=self._backend(0),
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("/sccache", "--stop-server"),
                ("/sccache", "--start-server"),
                ("backend",),
                ("post-steps",),
                "BUILDSTATUS TIERS package check",
                "BUILDSTATUS TIER_START package",
                (
                    "python3",
                    "-m",
                    "mozbuild.action.package_configured",
                    "--mode=package",
                    "--ab-cd=de",
                ),
                "BUILDSTATUS TIER_FINISH package",
                "BUILDSTATUS TIER_START check",
                ("python3", "-m", "mozbuild.action.check_tests"),
                "BUILDSTATUS TIER_FINISH check",
                ("/sccache", "--stop-server"),
            ],
        )
        self.assertNotIn("MAKEFLAGS", full[2][-1])
        self.assertEqual(self.jobserver_makes, [])

    def test_backend_build_without_build_method(self):
        status, calls, _ = self._run(
            make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"],
            environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
            post_status=0,
            build=self._backend(None),
        )
        self.assertIsNone(status)
        self.assertEqual(
            calls,
            [
                ("/sccache", "--stop-server"),
                ("/sccache", "--start-server"),
                ("backend",),
                ("/sccache", "--stop-server"),
            ],
        )

    def test_make_build_failure_stops_sccache(self):
        status, calls, _ = self._run(
            make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"],
            make_status=(2,),
            environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
        )
        self.assertEqual(status, 2)
        self.assertEqual(
            calls,
            [
                ("/sccache", "--stop-server"),
                ("/sccache", "--start-server"),
                ("make", "--output-sync=line"),
                ("/sccache", "--stop-server"),
            ],
        )

    def test_make_build_sccache_stats(self):
        status, calls, _ = self._run(
            make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"],
            environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
            substs={"SCCACHE_VERBOSE_STATS": True, "CCACHE": "/sccache"},
        )
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("/sccache", "--stop-server"),
                ("/sccache", "--start-server"),
                ("make", "--output-sync=line"),
                ("/sccache", "--show-adv-stats", "--stats-format=json"),
                "===SCCACHE STATS===",
                ("/sccache", "--show-adv-stats"),
                "===================",
                ("/sccache", "--stop-server"),
            ],
        )
        with open(os.path.join(self._tmp.name, "sccache-stats.json")) as fh:
            self.assertEqual(fh.read(), "{}")

    def test_make_build_sccache_stats_without_upload_path(self):
        cwd = os.getcwd()
        os.chdir(self._tmp.name)
        try:
            status, calls, _ = self._run(
                substs={"SCCACHE_VERBOSE_STATS": True, "CCACHE": "/sccache"},
            )
        finally:
            os.chdir(cwd)
        self.assertEqual(status, 0)
        self.assertEqual(
            calls,
            [
                ("make",),
                "===SCCACHE STATS===",
                ("/sccache", "--show-adv-stats"),
                "===================",
            ],
        )
        self.assertNotIn("sccache-stats.json", os.listdir(self._tmp.name))

    def test_make_build_sccache_stats_failure(self):
        status, calls, _ = self._run(
            make_status=(2,),
            substs={"SCCACHE_VERBOSE_STATS": True, "CCACHE": "/sccache"},
        )
        self.assertEqual(status, 2)
        self.assertEqual(calls, [("make",)])

    def test_make_build_sccache_without_upload_path(self):
        status, calls, _ = self._run(
            make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"]
        )
        self.assertEqual(status, 1)
        self.assertEqual(calls, [("/sccache", "--stop-server")])

    def test_make_build_sccache_start_failure(self):
        driver = self._driver

        def failing_start(*args):
            result = driver(*args)
            run = result.run_process.side_effect
            result.run_process.side_effect = lambda args, **kwargs: (
                run(args, **kwargs) or int("--start-server" in args)
            )
            return result

        with mock.patch.object(self, "_driver", failing_start):
            status, calls, _ = self._run(
                make_extra=["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"],
                environ={"MOZ_AUTOMATION": "1", "UPLOAD_PATH": self._tmp.name},
            )
        self.assertEqual(status, 1)
        self.assertEqual(
            calls, [("/sccache", "--stop-server"), ("/sccache", "--start-server")]
        )


class TestManagedSccache(unittest.TestCase):
    def test_managed_sccache_last_assignment(self):
        self.assertEqual(
            building.managed_sccache([
                "MOZBUILD_MANAGE_SCCACHE_DAEMON=/shared/sccache",
                "MOZBUILD_MANAGE_SCCACHE_DAEMON=/local/sccache",
            ]),
            "/local/sccache",
        )

    def test_managed_sccache_environment(self):
        with mock.patch.dict(
            os.environ, {"MOZBUILD_MANAGE_SCCACHE_DAEMON": "/env/sccache"}
        ):
            self.assertEqual(building.managed_sccache([]), "/env/sccache")
            self.assertEqual(
                building.managed_sccache(["MOZBUILD_MANAGE_SCCACHE_DAEMON=/sccache"]),
                "/sccache",
            )


ALL_STEPS = {
    "MOZ_AUTOMATION_PACKAGE_TESTS": "1",
    "MOZ_AUTOMATION_BUILD_SYMBOLS": "1",
    "MOZ_AUTOMATION_UPLOAD_SYMBOLS": "1",
    "MOZ_AUTOMATION_PACKAGE": "1",
    "MOZ_AUTOMATION_PACKAGE_GENERATED_SOURCES": "1",
    "MOZ_AUTOMATION_UPLOAD": "1",
    "MOZ_AUTOMATION_CHECK": "1",
}

COMPILED = {
    "COMPILE_ENVIRONMENT": True,
    "ENABLE_TESTS": True,
    "MOZ_WIDGET_TOOLKIT": "gtk",
}


STEPS = [
    "package-tests",
    "buildsymbols",
    "uploadsymbols",
    "package",
    "package-generated-sources",
    "upload",
    "check",
]


class TestSelectAutomationSteps(unittest.TestCase):
    def test_select_automation_steps(self):
        self.assertEqual(building.select_automation_steps(COMPILED, ALL_STEPS), STEPS)

    def test_select_automation_steps_disabled_variable(self):
        self.assertEqual(
            building.select_automation_steps(
                COMPILED,
                {"MOZ_AUTOMATION_PACKAGE": "0", "MOZ_AUTOMATION_UPLOAD": "1"},
            ),
            ["upload"],
        )

    def test_select_automation_steps_without_tests(self):
        self.assertEqual(
            building.select_automation_steps(
                {"COMPILE_ENVIRONMENT": True, "MOZ_WIDGET_TOOLKIT": "gtk"}, ALL_STEPS
            ),
            STEPS[1:],
        )

    def test_select_automation_steps_without_widget_toolkit(self):
        self.assertEqual(
            building.select_automation_steps(
                {"COMPILE_ENVIRONMENT": True, "ENABLE_TESTS": True}, ALL_STEPS
            ),
            STEPS[1:],
        )

    def test_select_automation_steps_no_compile_environment(self):
        self.assertEqual(
            building.select_automation_steps(
                {"ENABLE_TESTS": True, "MOZ_WIDGET_TOOLKIT": "gtk"}, ALL_STEPS
            ),
            ["package-tests", "upload"],
        )

    def test_select_automation_steps_artifact_build(self):
        self.assertEqual(
            building.select_automation_steps(
                {
                    "MOZ_ARTIFACT_BUILDS": True,
                    "ENABLE_TESTS": True,
                    "MOZ_WIDGET_TOOLKIT": "gtk",
                },
                {**ALL_STEPS, "USE_ARTIFACT": "1"},
            ),
            STEPS[:-1],
        )

    def test_select_automation_steps_profile_generate(self):
        self.assertEqual(
            building.select_automation_steps(
                {**COMPILED, "MOZ_PROFILE_GENERATE": True}, ALL_STEPS
            ),
            STEPS[:-1],
        )

    def test_select_automation_steps_cross_compile(self):
        cross = {**COMPILED, "CROSS_COMPILE": True, "HOST_OS_ARCH": Kernel("Linux")}
        self.assertEqual(
            building.select_automation_steps(
                {**cross, "OS_TARGET": "Android", "TARGET_CPU": "x86_64"}, ALL_STEPS
            ),
            STEPS[:-1],
        )
        self.assertEqual(
            building.select_automation_steps(
                {**cross, "OS_TARGET": "Linux", "TARGET_CPU": "aarch64"}, ALL_STEPS
            ),
            STEPS[:-1],
        )
        self.assertEqual(
            building.select_automation_steps(
                {**cross, "OS_TARGET": "Linux", "TARGET_CPU": "x86"}, ALL_STEPS
            ),
            STEPS,
        )


class TestRunAutomationSteps(unittest.TestCase):
    def _run(self, steps, statuses=None, waits=None, keep_going=False):
        lock = threading.Lock()
        events = []
        failed = threading.Event()
        seen = {
            "failed": failed,
            **{
                (action, step): threading.Event()
                for action in ("start", "finish")
                for step in steps
            },
        }

        def record(action, step):
            with lock:
                events.append((action, step))
            seen[action, step].set()

        def run_step(step):
            record("start", step)
            if wait := (waits or {}).get(step):
                seen[wait].wait(10)
            record("finish", step)
            return (statuses or {}).get(step, 0)

        with mock.patch.object(building, "threading", mock.Mock(Event=lambda: failed)):
            return building.run_automation_steps(steps, run_step, keep_going), events

    def test_run_automation_steps_order(self):
        steps = building.select_automation_steps(COMPILED, ALL_STEPS)
        status, events = self._run(steps)

        self.assertEqual(status, 0)
        for step in steps:
            start = events.index(("start", step))
            for dep in building.AUTOMATION_STEP_DEPS.get(step, ()):
                self.assertLess(events.index(("finish", dep)), start, (dep, step))
        self.assertEqual(events[-1], ("finish", "check"))

    def test_run_automation_steps_failure(self):
        status, events = self._run(
            ["package", "buildsymbols", "upload"],
            statuses={"package": 3},
            waits={"package": ("start", "buildsymbols")},
        )

        self.assertEqual(status, 3)
        self.assertEqual(
            sorted(step for action, step in events if action == "start"),
            ["buildsymbols", "package"],
        )

    WAITS = {
        "package": ("start", "buildsymbols"),
        "buildsymbols": "failed",
    }

    def _run_after_failure(self, keep_going):
        status, events = self._run(
            ["package", "buildsymbols", "uploadsymbols"],
            statuses={"package": 3},
            waits=self.WAITS,
            keep_going=keep_going,
        )
        self.assertEqual(status, 3)
        return sorted(step for action, step in events if action == "start")

    def test_run_automation_steps_failure_stops_new_steps(self):
        self.assertEqual(
            self._run_after_failure(keep_going=False), ["buildsymbols", "package"]
        )

    def test_run_automation_steps_failure_status_after_skip(self):
        status, events = self._run(
            ["buildsymbols", "uploadsymbols", "package"],
            statuses={"package": 3},
            waits=self.WAITS,
        )
        self.assertEqual(status, 3)
        self.assertEqual(
            sorted(step for action, step in events if action == "start"),
            ["buildsymbols", "package"],
        )

    def test_run_automation_steps_failure_keep_going(self):
        self.assertEqual(
            self._run_after_failure(keep_going=True),
            ["buildsymbols", "package", "uploadsymbols"],
        )


if __name__ == "__main__":
    mozunit.main()
