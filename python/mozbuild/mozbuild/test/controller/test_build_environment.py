# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import unittest
from unittest import mock

import mozunit

from mozbuild.base import build_environment, color_cflags, mozconfig_exports


class TestBuildEnvironment(unittest.TestCase):
    def test_mozconfig_exports(self):
        self.assertEqual(
            mozconfig_exports([
                "export FOO=bar",
                "export EMPTY=",
                "export NOVALUE",
                "MOZ_MAKE_FLAGS=-j4",
                "UPLOAD_EXTRA_FILES=a",
            ]),
            {"FOO": "bar", "EMPTY": ""},
        )

    def test_mozconfig_exports_none(self):
        self.assertEqual(mozconfig_exports(None), {})

    def test_build_environment(self):
        self.assertEqual(
            build_environment(
                ["export FOO=mozconfig", "export LIB=mozconfig"],
                {
                    "BUILDCACHE_DIR": "/buildcache",
                    "CCACHE_DIR": "/ccache",
                    "LIB": "lib",
                    "SCCACHE_BASEDIRS": "",
                    "SCCACHE_CLIENT_SIDE": "1",
                    "SCCACHE_DIR": "/sccache",
                    "SCCACHE_VERBOSE_STATS": "1",
                },
                {
                    "FOO": "append",
                    "MOZ_PROFILE_GENERATE": "1",
                    "SCCACHE_CLIENT_SIDE": "append",
                },
            ),
            {
                "FOO": "mozconfig",
                "MOZ_PROFILE_GENERATE": "1",
                "BUILDCACHE_DIR": "/buildcache",
                "CCACHE_DIR": "/ccache",
                "LIB": "mozconfig",
                "SCCACHE_CLIENT_SIDE": "1",
                "SCCACHE_DIR": "/sccache",
            },
        )

    def test_color_cflags(self):
        substs = {"COLOR_CFLAGS": "-fcolor-diagnostics"}
        tty = {"MACH_STDOUT_ISATTY": "1"}
        self.assertEqual(color_cflags(substs, tty), "-fcolor-diagnostics")
        self.assertEqual(color_cflags(substs, {}), "")
        self.assertEqual(color_cflags(substs, {**tty, "TERM_PROGRAM": "iTerm.app"}), "")
        self.assertEqual(color_cflags({}, tty), "")

    def test_build_environment_color(self):
        substs = {"COLOR_CFLAGS": "-fcolor-diagnostics"}
        with mock.patch.dict(os.environ, {"MACH_STDOUT_ISATTY": "1"}, clear=True):
            self.assertEqual(
                build_environment(None, substs, {}),
                {"MOZ_COLOR_CFLAGS": "-fcolor-diagnostics"},
            )
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(build_environment(None, substs, {}), {})

    def test_build_environment_crash_diagnostics(self):
        environ = {"MOZ_AUTOMATION": "1", "UPLOAD_PATH": "/upload"}
        with mock.patch.dict(os.environ, environ, clear=True):
            self.assertEqual(
                build_environment(None, {}, {}),
                {"CLANG_CRASH_DIAGNOSTICS_DIR": "/upload"},
            )


if __name__ == "__main__":
    mozunit.main()
