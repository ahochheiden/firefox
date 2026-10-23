# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import tempfile
import unittest
from io import StringIO
from unittest import mock

import mozunit

from mozbuild.action import package_compare

_SUBSTS = {"MOZ_PKG_BINPATH": "bin", "OS_ARCH": "Linux"}


class TestPackageCompare(unittest.TestCase):
    def _write(self, path, body):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(body)

    def _compare(
        self,
        manifest_lines,
        staged,
        substs=None,
        defines=(),
        configured=None,
        source="dist",
        locale_lines=(),
        pass_manifest=True,
    ):
        substs = {"MOZ_BUILD_APP": "browser", **(substs or _SUBSTS)}
        with tempfile.TemporaryDirectory() as tmp:
            manifest = os.path.join(tmp, "package-manifest.in")
            substs["MOZ_PKG_MANIFEST"] = manifest
            lines = ("#filter substitution", *manifest_lines)
            body = "".join(f"{line}\n" for line in lines)
            self._write(manifest, body)
            self._write(
                os.path.join(tmp, "browser", "installer", "locale-manifest.in"),
                "".join(f"{line}\n" for line in locale_lines),
            )
            for rel in staged:
                self._write(os.path.join(tmp, "dist", rel), "")

            out = StringIO()
            with mock.patch.multiple(
                package_compare.buildconfig,
                substs=substs,
                defines={"ALLDEFINES": configured or {}},
                topobjdir=tmp,
            ):
                rc = package_compare.package_compare(
                    manifest=manifest if pass_manifest else None,
                    source=source and os.path.join(tmp, source),
                    defines=defines,
                    output=out,
                )
        return rc, out.getvalue().splitlines()

    def test_match(self):
        rc, lines = self._compare(["bin/one", "bin/two"], ["bin/one", "bin/two"])

        self.assertEqual(rc, 0)
        self.assertEqual(lines, [])

    def test_missing_from_manifest(self):
        rc, lines = self._compare(["bin/one"], ["bin/one", "bin/extra"])

        self.assertEqual(rc, 0)
        self.assertIn("+bin/extra", lines)

    def test_missing_from_tree(self):
        _, lines = self._compare(["bin/one", "bin/absent"], ["bin/one"])

        self.assertIn("-bin/absent", lines)

    def test_manifest_outside_binpath(self):
        _, lines = self._compare(
            ["bin/one", "[browser]", "other/thing", "binary/thing"], ["bin/one"]
        )

        self.assertEqual(lines, [])

    def test_manifest_absolute_path(self):
        rc, lines = self._compare(["/bin/one"], ["bin/one"])

        self.assertEqual(rc, 0)
        self.assertIn("+bin/one", lines)

    def test_tree_outside_binpath(self):
        _, lines = self._compare(["bin/one"], ["bin/one", "host/bin/mar"])

        self.assertEqual(lines, [])

    def test_defines(self):
        _, lines = self._compare(
            ["#ifdef MOZ_EXTRA", "bin/extra", "#endif", "bin/one"],
            ["bin/one", "bin/extra"],
            defines=["MOZ_EXTRA=1"],
        )

        self.assertEqual(lines, [])

    def test_defines_undefined(self):
        _, lines = self._compare(
            ["#ifdef MOZ_EXTRA", "bin/extra", "#endif", "bin/one"],
            ["bin/one", "bin/extra"],
        )

        self.assertIn("+bin/extra", lines)

    def test_package_defines(self):
        _, lines = self._compare(
            ["#ifdef MOZ_EXTRA", "bin/extra", "#endif", "bin/one", "bin/@LPROJ_ROOT@"],
            ["bin/one", "bin/extra", "bin/en"],
            substs={**_SUBSTS, "PACKAGE_TOOLKIT_DEFINES": "-DMOZ_EXTRA=1"},
        )

        self.assertEqual(lines, [])

    def test_locale_manifest_define(self):
        _, lines = self._compare(
            ["#ifdef PKG_LOCALE_MANIFEST", "#include @PKG_LOCALE_MANIFEST@", "#endif"],
            ["bin/locale"],
            locale_lines=["bin/locale"],
        )

        self.assertEqual(lines, [])

    def test_manifest_default(self):
        rc, lines = self._compare(["bin/one"], ["bin/one"], pass_manifest=False)

        self.assertEqual(rc, 0)
        self.assertEqual(lines, [])

    def test_manifest_not_configured(self):
        with mock.patch.multiple(
            package_compare.buildconfig, substs=_SUBSTS, topobjdir="/obj"
        ), mock.patch("sys.stderr", new_callable=StringIO) as err:
            rc = package_compare.package_compare()

        self.assertEqual(rc, 1)
        self.assertEqual(err.getvalue(), "This application has no package manifest.\n")

    def test_defines_configured(self):
        _, lines = self._compare(
            ["#ifdef MOZ_EXTRA", "bin/extra", "#endif", "bin/one"],
            ["bin/one", "bin/extra"],
            configured={"MOZ_EXTRA": 1},
        )

        self.assertEqual(lines, [])

    def test_defines_override_configured(self):
        _, lines = self._compare(
            ["@BINPATH@/one"],
            ["bin/one"],
            defines=["BINPATH=bin"],
            configured={"BINPATH": "elsewhere"},
        )

        self.assertEqual(lines, [])

    def test_binpath_macos(self):
        substs = {"MOZ_PKG_BINPATH": "Nightly.app/Contents/MacOS", "OS_ARCH": "Darwin"}
        _, lines = self._compare(
            ["Nightly.app/Contents/MacOS/one"],
            ["Nightly.app/Contents/MacOS/one"],
            substs=substs,
        )

        self.assertEqual(lines, [])

    def test_binpath_substituted(self):
        _, lines = self._compare(
            ["@BINPATH@/one"], ["bin/one"], defines=["BINPATH=bin"]
        )

        self.assertEqual(lines, [])

    def test_staged_tree_missing(self):
        rc, lines = self._compare(["bin/one"], [])

        self.assertEqual(rc, 1)
        self.assertEqual(lines, [])

    def test_source_default(self):
        rc, lines = self._compare(["bin/one"], ["bin/one"], source=None)

        self.assertEqual(rc, 0)
        self.assertEqual(lines, [])


if __name__ == "__main__":
    mozunit.main()
