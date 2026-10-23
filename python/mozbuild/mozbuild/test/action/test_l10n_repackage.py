# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import contextlib
import unittest
from pathlib import Path
from unittest import mock

import mozunit

from mozbuild.action import l10n_repackage, nsis_build, nsis_stage

_SUBSTS = {
    "MAKENSISU": "makensis",
    "MAKENSISU_FLAGS": "-nocd",
}


class TestBuildUninstaller(unittest.TestCase):
    def _run(self, locale="de", stage_rc=0, build_rc=0):
        with contextlib.ExitStack() as es:
            es.enter_context(
                mock.patch.object(l10n_repackage.buildconfig, "substs", _SUBSTS)
            )
            stage = es.enter_context(
                mock.patch.object(nsis_stage, "stage_repack", return_value=stage_rc)
            )
            build = es.enter_context(
                mock.patch.object(nsis_build, "nsis_build", return_value=build_rc)
            )
            rc = l10n_repackage._build_uninstaller(
                installer_dir=Path("/obj/browser/installer/windows"),
                locale=locale,
                real_locale_mergedir=Path("/obj/merged"),
                stagedist=Path("/obj/stage/dist"),
            )
        return rc, stage, build

    def test_builds_uninstaller_from_recorded_stage(self):
        rc, stage, build = self._run(locale="de")

        self.assertEqual(rc, 0)
        installer_dir = Path("/obj/browser/installer/windows")
        config_dir = installer_dir / "l10ngen" / "de"

        stage.assert_called_once_with(
            spec_path=installer_dir / "nsis-stage.json",
            config_dir=config_dir,
            ab_cd="de",
            real_locale_mergedir=Path("/obj/merged"),
        )

        build_kwargs = build.call_args.kwargs
        self.assertEqual(build_kwargs["config_dir"], config_dir)
        self.assertEqual(build_kwargs["nsi"], "uninstaller.nsi")
        self.assertEqual(build_kwargs["makensis"], "makensis")
        self.assertEqual(build_kwargs["makensis_flags"], ["-nocd"])
        self.assertEqual(
            build_kwargs["output"],
            str(Path("/obj/stage/dist") / "uninstall" / "helper.exe"),
        )

    def test_stage_failure_skips_build(self):
        rc, _, build = self._run(stage_rc=7)

        self.assertEqual(rc, 7)
        build.assert_not_called()

    def test_build_failure_propagates(self):
        rc, stage, build = self._run(build_rc=9)

        self.assertEqual(rc, 9)
        stage.assert_called_once()
        build.assert_called_once()


_PACKAGE_SUBSTS = {
    "MOZ_PKG_APPNAME": "firefox",
    "MOZ_PKG_VERSION": "156.0a1",
    "MOZ_PKG_PLATFORM": "mac",
    "PKG_SUFFIX": ".dmg",
    "MOZ_PKG_DIR_DEFAULT": "firefox",
    "MOZ_PKG_RESPATH": "Nightly.app/Contents/Resources",
    "JSSHELL_NAME": "jsshell-mac.zip",
}


class TestMain(unittest.TestCase):
    def _main(self, *args, environ=None):
        with contextlib.ExitStack() as es:
            es.enter_context(
                mock.patch.multiple(
                    l10n_repackage.buildconfig,
                    substs=_PACKAGE_SUBSTS,
                    topobjdir="/obj",
                )
            )
            es.enter_context(mock.patch.dict("os.environ", environ or {}, clear=True))
            repackage = es.enter_context(
                mock.patch.object(l10n_repackage, "l10n_repackage", return_value=0)
            )
            l10n_repackage.main([
                "--locale=de",
                "--mach=/src/mach",
                "--l10n-stage=/obj/dist/l10n-stage/de",
                "--xpi-stage=/obj/dist/xpi-stage/locale-de",
                "--pkg-format=DMG",
                "--tar=tar",
                *args,
            ])
        return repackage.call_args.kwargs

    def _paths(self, kwargs):
        return {
            key: kwargs[key]
            for key in (
                "pkg_dir",
                "pkg_filename",
                "unpack_distdir",
                "stagedist",
                "en_us_package",
                "output",
            )
        }

    def test_main_defaults(self):
        self.assertEqual(
            self._paths(self._main()),
            {
                "pkg_dir": "firefox",
                "pkg_filename": "firefox-156.0a1.de.mac.dmg",
                "unpack_distdir": Path("/obj/dist/l10n-stage/de/firefox"),
                "stagedist": Path("/obj/dist/l10n-stage/de/firefox"),
                "en_us_package": Path("/obj/dist/firefox-156.0a1.en-US.mac.dmg"),
                "output": Path("/obj/dist/firefox-156.0a1.de.mac.dmg"),
            },
        )

    def test_main_environment(self):
        self.assertEqual(
            self._paths(
                self._main(
                    "--moz-widget-toolkit=cocoa",
                    environ={"MOZ_SIMPLE_PACKAGE_NAME": "target", "MOZ_PKG_DIR": "pkg"},
                )
            ),
            {
                "pkg_dir": "pkg",
                "pkg_filename": "target.dmg",
                "unpack_distdir": Path("/obj/dist/l10n-stage/de/pkg"),
                "stagedist": Path(
                    "/obj/dist/l10n-stage/de/pkg/Nightly.app/Contents/Resources"
                ),
                "en_us_package": Path("/obj/dist/target.dmg"),
                "output": Path("/obj/dist/target.dmg"),
            },
        )

    def test_main_explicit(self):
        self.assertEqual(
            self._paths(
                self._main(
                    "--moz-widget-toolkit=cocoa",
                    "--pkg-dir=explicit",
                    "--pkg-filename=explicit.dmg",
                    "--unpack-distdir=/stage/unpack",
                    "--stagedist=/stage/dist",
                    "--en-us-package=/dist/en-US.dmg",
                    "--output=/dist/out.dmg",
                    environ={"MOZ_SIMPLE_PACKAGE_NAME": "target", "MOZ_PKG_DIR": "pkg"},
                )
            ),
            {
                "pkg_dir": "explicit",
                "pkg_filename": "explicit.dmg",
                "unpack_distdir": Path("/stage/unpack"),
                "stagedist": Path("/stage/dist"),
                "en_us_package": Path("/dist/en-US.dmg"),
                "output": Path("/dist/out.dmg"),
            },
        )


if __name__ == "__main__":
    mozunit.main()
