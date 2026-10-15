# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import sys
import tempfile
import unittest
from unittest import mock

import mozpack.path as mozpath
import mozunit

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


if __name__ == "__main__":
    mozunit.main()
