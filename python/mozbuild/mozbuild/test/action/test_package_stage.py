# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import plistlib
import tempfile
import unittest
from unittest import mock

import mozunit
from mozpack.errors import AccumulatedErrors, ErrorMessage, errors
from mozpack.mozjar import JarReader

from mozbuild.action import package_stage

_SUBSTS = {"OS_ARCH": "Linux", "OMNIJAR_NAME": "omni.ja"}
_DEFINES = {"ALLDEFINES": {}}


class TestPackageStageMain(unittest.TestCase):
    def _run(self, argv):
        with mock.patch.object(package_stage, "package_stage", return_value=0) as m:
            rc = package_stage.main(argv)
        self.assertEqual(rc, 0)
        return m.call_args.kwargs

    def test_positional_arguments(self):
        kwargs = self._run(["package-manifest.in", "dist", "dist/firefox"])

        self.assertEqual(kwargs["manifest"], "package-manifest.in")
        self.assertEqual(kwargs["source"], "dist")
        self.assertEqual(kwargs["destination"], "dist/firefox")

    def test_no_manifest(self):
        kwargs = self._run(["dist", "dist/firefox"])

        self.assertIsNone(kwargs["manifest"])
        self.assertEqual(kwargs["source"], "dist")
        self.assertEqual(kwargs["destination"], "dist/firefox")

    def test_options(self):
        kwargs = self._run([
            "-DAB_CD=de",
            "-DMOZ_OMNIJAR=1",
            "--format",
            "flat",
            "--removals",
            "removed-files.in",
            "--ignore-errors",
            "--ignore-broken-symlinks",
            "--minify",
            "--minify-js",
            "--minify-pdfjs",
            "--jarlog",
            "jarlog/en-US.log",
            "--compress",
            "none",
            "--no-pkg-files",
            "mangle*",
            "--no-pkg-files",
            "*.dSYM",
            "package-manifest.in",
            "dist",
            "dist/firefox",
            "--non-resource",
            "defaults/*",
            "greprefs.js",
        ])

        self.assertEqual(kwargs["defines"], ["AB_CD=de", "MOZ_OMNIJAR=1"])
        self.assertEqual(kwargs["package_format"], "flat")
        self.assertEqual(kwargs["removals"], "removed-files.in")
        self.assertTrue(kwargs["ignore_errors"])
        self.assertTrue(kwargs["ignore_broken_symlinks"])
        self.assertTrue(kwargs["minify"])
        self.assertTrue(kwargs["minify_js"])
        self.assertTrue(kwargs["minify_pdfjs"])
        self.assertEqual(kwargs["jarlog"], "jarlog/en-US.log")
        self.assertEqual(kwargs["compress"], "none")
        self.assertEqual(kwargs["no_pkg_files"], ["mangle*", "*.dSYM"])
        self.assertEqual(kwargs["non_resources"], ["defaults/*", "greprefs.js"])

    def test_defaults(self):
        kwargs = self._run(["dist", "dist/firefox"])

        self.assertEqual(kwargs["defines"], [])
        self.assertEqual(kwargs["package_format"], "omni")
        self.assertIsNone(kwargs["removals"])
        self.assertIsNone(kwargs["jarlog"])
        self.assertEqual(kwargs["compress"], "deflate")
        self.assertIsNone(kwargs["no_pkg_files"])
        self.assertEqual(kwargs["non_resources"], [])
        self.assertFalse(kwargs["ignore_errors"])

    def test_return_code(self):
        with mock.patch.object(package_stage, "package_stage", return_value=3):
            rc = package_stage.main(["dist", "staged"])

        self.assertEqual(rc, 3)


class TestPackageStage(unittest.TestCase):
    def _tree(self, root):
        source = os.path.join(root, "dist")
        os.makedirs(os.path.join(source, "bin"))
        for name in ("foo.txt", "bar.txt", "nsinstall"):
            with open(os.path.join(source, "bin", name), "w") as f:
                f.write(name)
        removals = os.path.join(root, "removed-files.in")
        with open(removals, "w") as f:
            f.write("foo.txt\n")
        return source, removals

    def _stage(self, source, destination, package_format="flat", **kwargs):
        with mock.patch.object(package_stage.buildconfig, "defines", _DEFINES):
            with mock.patch.object(package_stage.buildconfig, "substs", _SUBSTS):
                return package_stage.package_stage(
                    source=source,
                    destination=destination,
                    package_format=package_format,
                    **kwargs,
                )

    def _staged(self, destination):
        return sorted(
            os.path.relpath(os.path.join(d, n), destination)
            for d, _, names in os.walk(destination)
            for n in names
        )

    def test_no_manifest_stages_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)
            staged = os.path.join(tmp, "staged")

            self.assertEqual(self._stage(source, staged), 0)

            self.assertEqual(
                self._staged(staged), ["bar.txt", "foo.txt", "nsinstall", "precomplete"]
            )

    def _write(self, root, files):
        for path, content in files.items():
            full = os.path.join(root, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w") as f:
                f.write(content)

    def _read(self, path):
        with open(path) as f:
            return f.read()

    def test_extra_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)
            extra = os.path.join(tmp, "extra")
            self._write(extra, {"bin/baz.txt": "baz.txt"})
            staged = os.path.join(tmp, "staged")

            self.assertEqual(self._stage(source, staged, extra_sources=[extra]), 0)

            self.assertEqual(
                self._staged(staged),
                ["bar.txt", "baz.txt", "foo.txt", "nsinstall", "precomplete"],
            )

    def test_extra_sources_info_plist(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)
            with open(os.path.join(source, "bin", "Info.plist"), "wb") as f:
                plistlib.dump(
                    {"CFBundleName": "App", "MozillaDeveloperObjPath": "/obj"}, f
                )
            extra = os.path.join(tmp, "extra")
            self._write(extra, {"bin/baz.txt": "baz.txt"})
            manifest = os.path.join(tmp, "package-manifest.in")
            with open(manifest, "w") as f:
                f.write("[app]\n/bin/Info.plist\n/bin/baz.txt\n")
            staged = os.path.join(tmp, "staged")

            self.assertEqual(
                self._stage(source, staged, manifest=manifest, extra_sources=[extra]),
                0,
            )

            self.assertEqual(
                self._staged(staged), ["Info.plist", "baz.txt", "precomplete"]
            )
            with open(os.path.join(staged, "Info.plist"), "rb") as f:
                self.assertEqual(plistlib.load(f), {"CFBundleName": "App"})

    def _chrome_trees(self, tmp):
        source = os.path.join(tmp, "dist")
        self._write(
            source,
            {
                "bin/chrome.manifest": "manifest chrome/toolkit.manifest\n",
                "bin/chrome/toolkit.manifest": "content global toolkit/content/\n",
                "bin/chrome/toolkit/content/a.js": "a\n",
            },
        )
        extras = []
        for locale in ("de", "fr"):
            extra = os.path.join(tmp, locale)
            self._write(
                extra,
                {
                    "bin/chrome.manifest": f"manifest chrome/{locale}.manifest\n",
                    f"bin/chrome/{locale}.manifest": (
                        f"locale global {locale} {locale}/locale/{locale}/global/\n"
                    ),
                    f"bin/chrome/{locale}/locale/{locale}/global/x.properties": "x\n",
                },
            )
            extras.append(extra)
        return source, extras

    def test_extra_sources_chrome_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, extras = self._chrome_trees(tmp)
            staged = os.path.join(tmp, "staged")

            self.assertEqual(self._stage(source, staged, extra_sources=extras), 0)

            self.assertEqual(
                self._read(os.path.join(staged, "chrome.manifest")),
                "manifest chrome/chrome.manifest\n",
            )
            self.assertEqual(
                self._read(os.path.join(staged, "chrome", "chrome.manifest")),
                "locale global de de/locale/de/global/\n"
                "locale global fr fr/locale/fr/global/\n"
                "content global toolkit/content/\n",
            )

    def test_extra_sources_chrome_manifest_package_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, extras = self._chrome_trees(tmp)
            manifest = os.path.join(tmp, "package-manifest.in")
            with open(manifest, "w") as f:
                f.write(
                    "[app]\n"
                    "/bin/chrome/toolkit.manifest\n"
                    "/bin/chrome/toolkit/*\n"
                    "/bin/chrome/de.manifest\n"
                    "/bin/chrome/de/*\n"
                    "/bin/chrome/fr.manifest\n"
                    "/bin/chrome/fr/*\n"
                )
            staged = os.path.join(tmp, "staged")

            self.assertEqual(
                self._stage(source, staged, manifest=manifest, extra_sources=extras), 0
            )

            self.assertEqual(
                self._read(os.path.join(staged, "chrome.manifest")),
                "manifest chrome/chrome.manifest\n",
            )
            self.assertEqual(
                self._read(os.path.join(staged, "chrome", "chrome.manifest")),
                "content global toolkit/content/\n"
                "locale global de de/locale/de/global/\n"
                "locale global fr fr/locale/fr/global/\n",
            )

    def test_extra_sources_chrome_manifest_formats(self):
        expected = {
            "jar": [
                "chrome.manifest",
                "chrome/chrome.manifest",
                "chrome/de.jar",
                "chrome/fr.jar",
                "chrome/toolkit.jar",
                "precomplete",
            ],
            "omni": ["omni.ja", "precomplete"],
        }
        for package_format, files in expected.items():
            with self.subTest(package_format), tempfile.TemporaryDirectory() as tmp:
                source, extras = self._chrome_trees(tmp)
                staged = os.path.join(tmp, "staged")

                self.assertEqual(
                    self._stage(
                        source,
                        staged,
                        package_format=package_format,
                        extra_sources=extras,
                    ),
                    0,
                )

                self.assertEqual(
                    [f.replace(os.sep, "/") for f in self._staged(staged)], files
                )

    def test_extra_sources_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "dist")
            self._write(
                source,
                {
                    "bin/chrome.manifest": "manifest chrome/toolkit.manifest\n",
                    "bin/chrome/toolkit.manifest": "content global toolkit/content/\n",
                    "bin/chrome/toolkit/content/a.js": "a\n",
                    "bin/hyphenation/hyph.dic": "hyph",
                    "bin/localization/en-US/a.ftl": "en-US",
                    "bin/modules/a.sys.mjs": "module",
                },
            )
            extras = [os.path.join(tmp, locale) for locale in ("eo", "en-GB")]
            for extra in extras:
                locale = os.path.basename(extra)
                self._write(extra, {f"bin/localization/{locale}/a.ftl": locale})
            staged = os.path.join(tmp, "staged")

            self.assertEqual(
                self._stage(
                    source, staged, package_format="omni", extra_sources=extras
                ),
                0,
            )

            self.assertEqual(
                [e.filename for e in JarReader(os.path.join(staged, "omni.ja"))],
                [
                    "chrome.manifest",
                    "chrome/chrome.manifest",
                    "chrome/toolkit/content/a.js",
                    "hyphenation/hyph.dic",
                    "localization/en-GB/a.ftl",
                    "localization/en-US/a.ftl",
                    "localization/eo/a.ftl",
                    "modules/a.sys.mjs",
                ],
            )

    def test_extra_sources_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)
            extra = os.path.join(tmp, "extra")
            self._write(extra, {"bin/foo.txt": "other"})

            with self.assertRaises(AccumulatedErrors):
                self._stage(
                    source,
                    os.path.join(tmp, "staged"),
                    extra_sources=[extra],
                    ignore_errors=True,
                )

    def test_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)
            staged = os.path.join(tmp, "staged")

            self.assertEqual(
                self._stage(source, staged, contents={"bin/foo.txt": b"replaced"}), 0
            )

            self.assertEqual(self._read(os.path.join(staged, "foo.txt")), "replaced")
            self.assertEqual(self._read(os.path.join(staged, "bar.txt")), "bar.txt")

    def test_ignore_errors_per_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, removals = self._tree(tmp)

            lenient = os.path.join(tmp, "lenient")
            self.assertEqual(
                self._stage(source, lenient, removals=removals, ignore_errors=True), 0
            )
            self.assertIn("removed-files", self._staged(lenient))

            with self.assertRaises(AccumulatedErrors):
                self._stage(source, os.path.join(tmp, "strict"), removals=removals)

            self.assertEqual(errors._level, errors.ERROR)

    def test_error_policy_restored_on_raise(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)

            with self.assertRaises(ErrorMessage):
                self._stage(
                    source,
                    os.path.join(tmp, "unknown-format"),
                    package_format="bogus",
                    ignore_errors=True,
                )

            self.assertEqual(errors._level, errors.ERROR)

    def test_error_policy_restores_caller_level(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)

            errors.ignore_errors()
            try:
                self.assertEqual(self._stage(source, os.path.join(tmp, "staged")), 0)
                self.assertEqual(errors._level, errors.FATAL)
            finally:
                errors.ignore_errors(False)

    def test_no_pkg_files_per_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, _ = self._tree(tmp)

            filtered = os.path.join(tmp, "filtered")
            self.assertEqual(
                self._stage(source, filtered, no_pkg_files=["nsinstall*"]), 0
            )
            self.assertNotIn("nsinstall", self._staged(filtered))

            unfiltered = os.path.join(tmp, "unfiltered")
            self.assertEqual(self._stage(source, unfiltered), 0)
            self.assertIn("nsinstall", self._staged(unfiltered))


if __name__ == "__main__":
    mozunit.main()
