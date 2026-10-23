# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import mozpack.path as mozpath
import mozunit
from mozpack.manifests import InstallManifest

from mozbuild.action import mozjs_install

_SUBSTS = {
    "JS_LIBRARY_NAME": "mozjs-152",
    "MOZJS_MAJOR_VERSION": "152",
    "libdir": "/usr/lib",
    "includedir": "/usr/include",
    "bindir": "/usr/bin",
    "JS_SHARED_LIBRARY": True,
    "DLL_PREFIX": "lib",
    "DLL_SUFFIX": ".so",
    "LIB_PREFIX": "lib",
    "LIB_SUFFIX": "a",
    "OS_ARCH": "Linux",
}

_HEADERS = [
    "js/src/js-config.h",
    "mozglue/baseprofiler/public/ProfilingCategoryList.h",
    "js/public/PrefsGenerated.h",
]
_INTL_HEADERS = [
    "js/src/builtin/intl/collator_glue/collator_glue.h",
    "intl/bidi/unicode_bidi_ffi_generated.h",
]


class TestMozjsInstall(unittest.TestCase):
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmpdir)
        self.objdir = self.tmpdir / "obj"
        self.destdir = mozpath.normsep(str(self.tmpdir / "stage"))

    def _write(self, path, content="x"):
        path = self.objdir / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _objdir(self, *files, static_library="libjs_static.a"):
        for f in [
            "js/src/build/js.pc",
            "js/src/build/js-config",
            f"js/src/build/{static_library}",
            *_HEADERS,
            *files,
        ]:
            self._write(f)
        jsapi = self._write("dist/include/jsapi.h")
        self.jsapi_mode = stat.S_IMODE(jsapi.stat().st_mode)
        manifest = InstallManifest()
        manifest.add_copy(str(jsapi), "jsapi.h")
        path = self.objdir / "_build_manifests/install/dist_include"
        path.parent.mkdir(parents=True)
        manifest.write(path=str(path))

    def _install(self, substs):
        return mozjs_install.mozjs_install(substs, str(self.objdir), self.destdir)

    def _installed(self):
        stage = Path(self.destdir)
        return {
            p.relative_to(stage).as_posix(): stat.S_IMODE(p.stat().st_mode)
            for p in stage.rglob("*")
            if p.is_file()
        }

    def _expected(self, *extra):
        expected = {
            "usr/lib/pkgconfig/mozjs-152.pc": 0o755,
            "usr/include/mozjs-152/js-config.h": 0o644,
            "usr/include/mozjs-152/mozilla/ProfilingCategoryList.h": 0o644,
            "usr/include/mozjs-152/js/PrefsGenerated.h": 0o644,
            "usr/include/mozjs-152/jsapi.h": self.jsapi_mode,
            "usr/bin/js152-config": 0o755,
            "usr/lib/libjs_static.ajs": 0o755,
            "usr/lib/libmozjs-152.so": 0o755,
            "usr/bin/js152": 0o755,
        }
        expected.update(extra)
        return expected

    def _assert_installed(self, expected):
        installed = self._installed()
        if sys.platform == "win32":
            self.assertEqual(sorted(installed), sorted(expected))
        else:
            self.assertEqual(installed, expected)

    def test_linux(self):
        self._objdir("dist/bin/libmozjs-152.so", "dist/bin/js")

        self.assertEqual(self._install(_SUBSTS), 0)

        self._assert_installed(self._expected())
        self.assertTrue(
            (self.objdir / "js/src/build/install_dist_include.track").exists()
        )

    def test_intl_headers(self):
        self._objdir("dist/bin/libmozjs-152.so", "dist/bin/js", *_INTL_HEADERS)

        self.assertEqual(self._install({**_SUBSTS, "JS_HAS_INTL_API": True}), 0)

        self._assert_installed(
            self._expected(
                ("usr/include/mozjs-152/mozilla/intl/collator_glue.h", 0o644),
                (
                    "usr/include/mozjs-152/mozilla/intl/unicode_bidi_ffi_generated.h",
                    0o644,
                ),
            )
        )

    def test_windows(self):
        self._objdir(
            "dist/bin/mozjs-152.dll",
            "js/src/build/mozjs-152.lib",
            "dist/bin/js.exe",
            static_library="js_static.lib",
        )
        substs = {
            **_SUBSTS,
            "OS_ARCH": "WINNT",
            "DLL_PREFIX": "",
            "DLL_SUFFIX": ".dll",
            "LIB_PREFIX": "",
            "LIB_SUFFIX": "lib",
            "IMPORT_LIB_SUFFIX": "lib",
            "BIN_SUFFIX": ".exe",
        }

        self.assertEqual(self._install(substs), 0)

        expected = self._expected(
            ("usr/lib/mozjs-152.dll", 0o755),
            ("usr/lib/mozjs-152.lib", 0o755),
            ("usr/lib/js_static.libjs", 0o755),
            ("usr/bin/js152.exe", 0o755),
        )
        del expected["usr/lib/libjs_static.ajs"]
        del expected["usr/lib/libmozjs-152.so"]
        del expected["usr/bin/js152"]
        self._assert_installed(expected)

    def test_darwin(self):
        self._objdir("dist/bin/libmozjs-152.dylib", "dist/bin/js")
        substs = {
            **_SUBSTS,
            "OS_ARCH": "Darwin",
            "DLL_SUFFIX": ".dylib",
            "INSTALL_NAME_TOOL": "install_name_tool",
        }

        with mock.patch.object(mozjs_install.subprocess, "check_call") as check_call:
            self.assertEqual(self._install(substs), 0)

        check_call.assert_called_once_with([
            "install_name_tool",
            "-id",
            "/usr/lib/libmozjs-152.dylib",
            f"{self.destdir}/usr/lib/libmozjs-152.dylib",
        ])

    def test_darwin_install_name_tool_failure(self):
        self._objdir("dist/bin/libmozjs-152.dylib", "dist/bin/js")
        substs = {
            **_SUBSTS,
            "OS_ARCH": "Darwin",
            "DLL_SUFFIX": ".dylib",
            "INSTALL_NAME_TOOL": "install_name_tool",
        }
        error = mozjs_install.subprocess.CalledProcessError(3, "install_name_tool")

        with mock.patch.object(
            mozjs_install.subprocess, "check_call", side_effect=error
        ):
            self.assertEqual(self._install(substs), 3)

    def test_static_without_shell(self):
        self._objdir()
        substs = {**_SUBSTS, "JS_SHARED_LIBRARY": False, "JS_DISABLE_SHELL": True}

        self.assertEqual(self._install(substs), 0)

        expected = self._expected()
        del expected["usr/lib/libmozjs-152.so"]
        del expected["usr/bin/js152"]
        self._assert_installed(expected)

    @unittest.skipIf(sys.platform == "win32", "needs symlinks")
    def test_existing_symlink(self):
        self._objdir("dist/bin/libmozjs-152.so", "dist/bin/js")
        other = self.tmpdir / "other"
        other.write_text("other", encoding="utf-8")
        shell = Path(self.destdir) / "usr/bin/js152"
        shell.parent.mkdir(parents=True)
        shell.symlink_to(other)

        self.assertEqual(self._install(_SUBSTS), 0)

        self.assertFalse(shell.is_symlink())
        self.assertEqual(other.read_text(encoding="utf-8"), "other")

    def test_missing_input(self):
        self._objdir("dist/bin/js")

        with mock.patch("sys.stderr") as stderr:
            self.assertEqual(self._install(_SUBSTS), 1)

        self.assertFalse(os.path.exists(self.destdir))
        self.assertIn(
            "dist/bin/libmozjs-152.so",
            "".join(c.args[0] for c in stderr.write.call_args_list),
        )


if __name__ == "__main__":
    mozunit.main()
