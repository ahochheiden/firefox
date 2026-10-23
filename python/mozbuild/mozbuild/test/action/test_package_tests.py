# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import mozpack.path as mozpath
import mozunit
from mozpack.manifests import InstallManifest

from mozbuild.action import package_tests

SOURCE_FILES = (
    "mach",
    "testing/config/.hidden",
    "testing/config/mozbase_requirements.txt",
    "testing/config/sub/a.txt",
    "python/mach/mach/main.py",
    "testing/tools/mach_test_package_initialize.py",
    "js/src/tests/jsreftest.html",
    "js/src/tests/shell.js",
    "js/src/tests/browser.js",
    "js/src/tests/js-test-driver-end.js",
    "js/src/tests/user.js",
    "js/src/tests/jstests.py",
    "js/src/tests/README.txt",
    "js/src/tests/non262/a.js",
    "js/src/tests/shell/b.js",
    "js/src/tests/test/c.js",
    "js/src/tests/test262/d.js",
    *(
        f"testing/gtest/{name}"
        for name in (
            "gtest_filter_sets.py",
            "gtest_filter_sets.yml",
            "rungtests.py",
            "remotegtests.py",
            "suites.py",
            "mach_test_package_commands.py",
        )
    ),
)

OBJDIR_FILES = (
    "dist/xpi-stage/specialpowers@mozilla.org.xpi/manifest.json",
    "dist/cppunittests/TestA.exe",
    "dist/cppunittests/TestA.pdb",
    "dist/bin/jsapi-tests.exe",
    "dist/bin/jsapi-tests.pdb",
    "dist/bin/dependentlibs.list",
    "dist/bin/dependentlibs.list.gtest",
    "dist/bin/gtest/xul.dll",
    "dist/bin/gtest/xul.dll.buildid.txt",
    "_tests/gtest/dependentlibs.list.gtest",
    "mozinfo.json",
)


class TestPackageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.topsrcdir = mozpath.join(self._tmp.name, "src")
        self.topobjdir = mozpath.join(self._tmp.name, "obj")
        self.stage = mozpath.join(self.topobjdir, "dist", "test-stage")
        for path in SOURCE_FILES:
            self._write(mozpath.join(self.topsrcdir, path))
        for path in OBJDIR_FILES:
            self._write(mozpath.join(self.topobjdir, path))
        with open(
            mozpath.join(self.topobjdir, "dist/bin/dependentlibs.list"), "w"
        ) as fh:
            fh.write("nss3.dll\nxul.dll\n")

    def tearDown(self):
        self._tmp.cleanup()

    def _write(self, path):
        os.makedirs(mozpath.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(path)

    def _stage(self, **substs):
        with mock.patch.object(package_tests.subprocess, "check_call") as check_call:
            package_tests.stage(substs, self.topsrcdir, self.topobjdir)
        return check_call

    def _staged(self):
        return sorted(
            mozpath.relpath(mozpath.join(root, name), self.stage)
            for root, dirs, files in os.walk(self.stage)
            for name in files
            + [d for d in dirs if not os.listdir(mozpath.join(root, d))]
        )

    def test_package_tests_stage(self):
        check_call = self._stage(TEST_PKGS_TARZST=["common"])
        self.assertEqual(
            self._staged(),
            [
                "bin/components",
                "certs",
                "config/mozbase_requirements.txt",
                "config/sub/a.txt",
                "extensions/specialpowers@mozilla.org.xpi/manifest.json",
                "mach",
                "modules",
                "tools/mach/mach/main.py",
                "tools/mach_initialize.py",
            ],
        )
        check_call.assert_not_called()

    def test_package_tests_stage_jstests(self):
        check_call = self._stage(TEST_PKGS_TARZST=["common", "jsreftest"])
        jstests = "jsreftest/tests/js/src/tests"
        self.assertEqual(
            [p for p in self._staged() if p.startswith("jsreftest/")],
            [
                f"{jstests}/browser.js",
                f"{jstests}/js-test-driver-end.js",
                f"{jstests}/jsreftest.html",
                f"{jstests}/non262/a.js",
                f"{jstests}/shell.js",
                f"{jstests}/shell/b.js",
                f"{jstests}/test/c.js",
                f"{jstests}/test262/d.js",
                f"{jstests}/user.js",
            ],
        )
        check_call.assert_called_once_with([
            sys.executable,
            mozpath.join(self.topsrcdir, "js/src/tests/jstests.py"),
            "--make-manifests",
            mozpath.join(self.stage, jstests),
        ])

    def test_package_tests_stage_cppunittests(self):
        self._stage(
            TEST_PKGS_TARZST=["common", "cppunittest"],
            COMPILE_ENVIRONMENT=True,
            BIN_SUFFIX=".exe",
            MOZ_COPY_PDBS=True,
        )
        self.assertEqual(
            [p for p in self._staged() if p.startswith("cppunittest/")],
            [
                "cppunittest/TestA.exe",
                "cppunittest/TestA.pdb",
                "cppunittest/jsapi-tests.exe",
                "cppunittest/jsapi-tests.pdb",
            ],
        )

    def test_package_tests_stage_cppunittests_strip(self):
        check_call = self._stage(
            TEST_PKGS_TARZST=["common", "cppunittest"],
            COMPILE_ENVIRONMENT=True,
            BIN_SUFFIX=".exe",
            OBJCOPY="objcopy",
            PKG_STRIP=True,
            STRIP_FLAGS=["--strip-debug"],
        )
        dist = mozpath.join(self.topobjdir, "dist")
        dest = mozpath.join(self.stage, "cppunittest")
        self.assertEqual(
            check_call.call_args_list,
            [
                mock.call([
                    "objcopy",
                    "--strip-debug",
                    mozpath.join(dist, "cppunittests", name),
                    mozpath.join(dest, name),
                ])
                for name in ("TestA.exe", "TestA.pdb")
            ]
            + [
                mock.call([
                    "objcopy",
                    "--strip-debug",
                    mozpath.join(dist, "bin", "jsapi-tests.exe"),
                    mozpath.join(dest, "jsapi-tests.exe"),
                ])
            ],
        )

    def test_package_tests_stage_cppunittests_no_compile_environment(self):
        self._stage(TEST_PKGS_TARZST=["common", "cppunittest"])
        self.assertFalse(os.path.exists(mozpath.join(self.stage, "cppunittest")))

    def test_package_tests_stage_gtest(self):
        check_call = self._stage(
            TEST_PKGS_TARZST=["common", "gtest"], OBJCOPY="objcopy"
        )
        self.assertEqual(
            [p for p in self._staged() if p.startswith("gtest/")],
            [
                "gtest/dependentlibs.list.gtest",
                "gtest/gtest_bin/gtest/xul.dll",
                "gtest/gtest_bin/gtest/xul.dll.buildid.txt",
                "gtest/gtest_filter_sets.py",
                "gtest/gtest_filter_sets.yml",
                "gtest/mach_test_package_commands.py",
                "gtest/mozinfo.json",
                "gtest/remotegtests.py",
                "gtest/rungtests.py",
                "gtest/suites.py",
            ],
        )
        check_call.assert_not_called()

    def test_package_tests_stage_gtest_strip(self):
        check_call = self._stage(
            TEST_PKGS_TARZST=["common", "gtest"], OBJCOPY="objcopy", PKG_STRIP=True
        )
        check_call.assert_called_once_with([
            "objcopy",
            "--strip-unneeded",
            mozpath.join(self.topobjdir, "dist/bin/gtest/xul.dll"),
            mozpath.join(self.stage, "gtest/gtest_bin/gtest/xul.dll"),
        ])

    def test_package_tests_stage_gtest_no_buildid(self):
        os.remove(mozpath.join(self.topobjdir, "dist/bin/gtest/xul.dll.buildid.txt"))
        with self.assertRaisesRegex(FileNotFoundError, "No gtest buildid file"):
            self._stage(TEST_PKGS_TARZST=["common", "gtest"])

    def test_package_tests_manifest(self):
        manifest = mozpath.join(self.topobjdir, "dist", "test_packages.json")
        self._write(manifest)
        paths = mock.Mock(basename="firefox", test_packages_file=manifest)
        with mock.patch.object(package_tests.subprocess, "check_call") as check_call:
            package_tests.write_test_packages_manifest(
                {
                    "JSSHELL_NAME": "jsshell.zip",
                    "TEST_PKGS_TARZST": ["common", "xpcshell"],
                },
                self.topsrcdir,
                paths,
            )
        self.assertFalse(os.path.exists(manifest))
        check_call.assert_called_once_with([
            sys.executable,
            mozpath.join(self.topsrcdir, "build", "gen_test_packages_manifest.py"),
            "--jsshell",
            "jsshell.zip",
            "--dest-file",
            manifest,
            "--common",
            "firefox.common.tests.tar.zst",
            "--xpcshell",
            "firefox.xpcshell.tests.tar.zst",
        ])

    def test_package_tests_stage_clears_stage(self):
        self._write(mozpath.join(self.stage, "stale.txt"))
        self._stage(TEST_PKGS_TARZST=["common"])
        self.assertNotIn("stale.txt", self._staged())

    def _archives(self, statuses):
        archive_dir = mozpath.join(self.topobjdir, "upload")
        with mock.patch.object(
            package_tests.subprocess, "call", side_effect=statuses
        ) as call:
            status = package_tests.write_test_archives(
                ["common", "xpcshell"], self.topobjdir, archive_dir, "firefox"
            )
        self.assertTrue(os.path.isdir(archive_dir))
        return status, call

    def test_package_tests_archives(self):
        status, call = self._archives([0, 0])
        self.assertEqual(status, 0)
        self.assertEqual(
            sorted(call.call_args_list),
            [
                mock.call(
                    [
                        sys.executable,
                        "-m",
                        "mozbuild.action.test_archive",
                        name,
                        mozpath.join(
                            self.topobjdir, "upload", f"firefox.{name}.tests.tar.zst"
                        ),
                    ],
                    cwd=self.topobjdir,
                )
                for name in ("common", "xpcshell")
            ],
        )

    def test_package_tests_install_test_files(self):
        source = mozpath.join(self.topsrcdir, "testing", "xpcshell", "head.js")
        self._write(source)
        manifest = InstallManifest()
        manifest.add_copy(source, "xpcshell/head.js")
        manifest.write(
            path=mozpath.join(
                self.topobjdir, "_build_manifests", "install", "_test_files"
            )
        )
        package_tests.install_test_files(self.topobjdir)
        self.assertEqual(
            sorted(
                mozpath.relpath(mozpath.join(root, name), self.topobjdir)
                for root, _, files in os.walk(mozpath.join(self.topobjdir, "_tests"))
                for name in files
            ),
            ["_tests/gtest/dependentlibs.list.gtest", "_tests/xpcshell/head.js"],
        )
        track = InstallManifest(
            path=mozpath.join(self.topobjdir, "install__test_files.track")
        )
        self.assertEqual(len(track), 1)
        self.assertIn("xpcshell/head.js", track)

    def test_package_tests_main_order(self):
        calls = mock.Mock()
        calls.download.return_value = 0
        calls.archives.return_value = 0
        substs = {"TEST_PKGS_TARZST": ["common"]}
        with contextlib.ExitStack() as es:
            es.enter_context(mock.patch.object(package_tests, "buildconfig"))
            package_tests.buildconfig.substs = substs
            package_tests.buildconfig.topsrcdir = self.topsrcdir
            package_tests.buildconfig.topobjdir = self.topobjdir
            es.enter_context(
                mock.patch.object(package_tests, "PackagePaths", return_value=calls)
            )
            for name, attr in (
                ("install_test_files", "install"),
                ("stage", "stage"),
                ("write_test_packages_manifest", "manifest"),
                ("write_test_archives", "archives"),
            ):
                es.enter_context(
                    mock.patch.object(package_tests, name, getattr(calls, attr))
                )
            es.enter_context(
                mock.patch.object(
                    package_tests.download_wpt_manifest, "main", calls.download
                )
            )
            es.enter_context(mock.patch.dict(os.environ, {"UPLOAD_PATH": "/upload"}))
            status = package_tests.main(["--ab-cd=de"])
        self.assertEqual(status, 0)
        self.assertEqual(
            [name for name, _, _ in calls.mock_calls],
            ["install", "stage", "manifest", "download", "archives"],
        )
        self.assertEqual(calls.install.call_args, mock.call(self.topobjdir))

    def test_package_tests_archives_failure(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as stderr:
            status, _ = self._archives(
                lambda args, cwd: {"common": 3, "xpcshell": 2}[args[3]]
            )
        self.assertEqual(status, 3)
        self.assertEqual(
            sorted(stderr.getvalue().splitlines()),
            [
                "Writing the common test archive failed with status 3",
                "Writing the xpcshell test archive failed with status 2",
            ],
        )


class TestPackageTestsMain(unittest.TestCase):
    SUBSTS = {
        "MOZ_PKG_APPNAME": "firefox",
        "MOZ_PKG_VERSION": "156.0a1",
        "MOZ_PKG_PLATFORM": "linux-x86_64",
        "PKG_SUFFIX": ".tar.xz",
        "MOZ_PKG_DIR_DEFAULT": "firefox",
        "JSSHELL_NAME": "jsshell.zip",
        "TEST_PKGS_TARZST": ["common"],
    }

    def _main(self, environ, download_status=0, argv=(), stage_error=None):
        with contextlib.ExitStack() as es:
            es.enter_context(
                mock.patch.object(package_tests.buildconfig, "substs", self.SUBSTS)
            )
            es.enter_context(
                mock.patch.object(package_tests.buildconfig, "topsrcdir", "/src")
            )
            es.enter_context(
                mock.patch.object(package_tests.buildconfig, "topobjdir", "/obj")
            )
            es.enter_context(mock.patch.object(package_tests, "install_test_files"))
            es.enter_context(
                mock.patch.object(package_tests, "stage", side_effect=stage_error)
            )
            es.enter_context(
                mock.patch.object(package_tests, "write_test_packages_manifest")
            )
            es.enter_context(
                mock.patch.object(
                    package_tests.download_wpt_manifest,
                    "main",
                    return_value=download_status,
                )
            )
            archives = es.enter_context(
                mock.patch.object(package_tests, "write_test_archives", return_value=0)
            )
            es.enter_context(mock.patch.dict(os.environ, environ, clear=True))
            return package_tests.main(list(argv)), archives

    def test_package_tests_main_upload_path(self):
        status, archives = self._main({"UPLOAD_PATH": "/upload"})
        self.assertEqual(status, 0)
        self.assertEqual(
            archives.call_args.args,
            (
                ["common"],
                "/obj",
                os.path.abspath("/upload"),
                "firefox-156.0a1.en-US.linux-x86_64",
            ),
        )

    def test_package_tests_main_dist(self):
        _, archives = self._main({})
        self.assertEqual(archives.call_args.args[2], os.path.abspath("/obj/dist"))

    def test_package_tests_main_upload_path_empty(self):
        _, archives = self._main({"UPLOAD_PATH": ""})
        self.assertEqual(archives.call_args.args[2], os.path.abspath("/obj/dist"))

    def test_package_tests_main_ab_cd(self):
        _, archives = self._main({}, argv=["--ab-cd=multi"])
        self.assertEqual(
            archives.call_args.args[3], "firefox-156.0a1.multi.linux-x86_64"
        )

    def test_package_tests_main_simple_package_name(self):
        _, archives = self._main({"MOZ_SIMPLE_PACKAGE_NAME": "target"})
        self.assertEqual(archives.call_args.args[3], "target")

    def test_package_tests_main_wpt_manifest_failure(self):
        status, archives = self._main({}, download_status=1)
        self.assertEqual(status, 1)
        self.assertEqual(archives.call_count, 0)

    def test_package_tests_main_stage_failure(self):
        status, archives = self._main(
            {}, stage_error=package_tests.subprocess.CalledProcessError(3, [])
        )
        self.assertEqual(status, 3)
        self.assertEqual(archives.call_count, 0)


if __name__ == "__main__":
    mozunit.main()
