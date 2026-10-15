# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import contextlib
import os
import tempfile
import unittest
from unittest import mock

import mozpack.path as mozpath
import mozunit

from mozbuild.controller import building
from mozbuild.controller.building import BuildDriver


class TestMakeBuild(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.calls = []

    def tearDown(self):
        self._tmp.cleanup()

    def _driver(self, make_extra, make_status, substs):
        statuses = iter(make_status)
        driver = mock.Mock(
            topsrcdir="/src",
            topobjdir=self._tmp.name,
            substs={"GMAKE": "make", **substs},
            mozconfig={"make_extra": make_extra, "make_flags": None, "path": None},
        )
        driver.resolve_config_guess.return_value = "x86_64-pc-linux-gnu"
        driver.resolve_num_jobs.return_value = 4
        driver.run_process.side_effect = lambda args, **kwargs: (
            self.calls.append((*args, kwargs["append_env"])) or 0
        )
        driver._run_make.side_effect = lambda target, **kwargs: (
            self.calls.append(("make", *target, kwargs["append_env"])) or next(statuses)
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
    ):
        driver = self.driver = self._driver(list(make_extra), make_status, substs or {})
        kwargs = {}
        if post_status is not None:

            def post_steps(env):
                self.calls.append(("post-steps", env))
                return post_status

            kwargs["post_steps"] = post_steps

        @contextlib.contextmanager
        def jobserver(jobs, make):
            yield makeflags

        def run(args, stdout, **kwargs):
            stdout.write("{}")
            self.calls.append((*args, kwargs["env"]))

        with mock.patch.dict(os.environ, environ or {}, clear=True), mock.patch.object(
            building, "jobserver", jobserver
        ), mock.patch.object(
            building, "make_version", return_value=(4, 4)
        ), mock.patch.object(building.subprocess, "run", side_effect=run):
            status = BuildDriver._run_make_build(
                driver,
                line_handler=self.calls.append,
                append_env={"FOO": "1"},
                **kwargs,
            )
        calls = [call if isinstance(call, str) else call[:-1] for call in self.calls]
        return status, calls, self.calls

    def test_make_build(self):
        status, calls, _ = self._run()
        self.assertEqual(status, 0)
        self.assertEqual(calls, [("make",)])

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
                ("make", "--output-sync=line", "automation/build"),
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
                ("make", "--output-sync=line", "automation/build"),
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
                ("make", "--output-sync=line", "automation/build"),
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


if __name__ == "__main__":
    mozunit.main()
