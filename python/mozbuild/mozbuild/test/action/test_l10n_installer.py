# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import contextlib
import os
import unittest
from pathlib import Path
from unittest import mock

import mozunit

from mozbuild.action import l10n_installer, package_application

_SUBSTS = {
    "MOZ_BUILD_APP": "browser",
    "MOZ_PKG_APPNAME": "firefox",
    "MOZ_PKG_VERSION": "156.0a1",
    "MOZ_PKG_PLATFORM": "win64",
    "PKG_SUFFIX": ".zip",
    "MOZ_PKG_DIR_DEFAULT": "firefox",
    "JSSHELL_NAME": "jsshell-win64.zip",
    "OS_ARCH": "WINNT",
    "OS_TARGET": "WINNT",
    "MAKENSISU": "makensis",
    "NSIS_SFX_MODULE": "other-licenses/7zstub/firefox/7zSD.Win32.sfx",
    "MOZ_STUB_INSTALLER": "1",
}


class TestL10nInstaller(unittest.TestCase):
    def _run(self, **substs):
        with contextlib.ExitStack() as es:
            for module in (l10n_installer, package_application):
                es.enter_context(
                    mock.patch.multiple(
                        module.buildconfig,
                        substs={**_SUBSTS, **substs},
                        topsrcdir="/src",
                        topobjdir="/obj",
                    )
                )
            es.enter_context(mock.patch.dict(os.environ, {}, clear=True))
            es.enter_context(mock.patch.object(package_application.os, "makedirs"))
            nsis_build = es.enter_context(
                mock.patch.object(
                    package_application.nsis_build, "nsis_build", return_value=0
                )
            )
            repackage = es.enter_context(
                mock.patch.object(package_application, "repackage_installer")
            )
            rc = l10n_installer.main(["--locale=de"])
        return rc, nsis_build, repackage

    def test_l10n_installer(self):
        rc, nsis_build, repackage = self._run()

        self.assertEqual(rc, 0)
        self.assertEqual(
            [
                (c.kwargs["nsi"], Path(c.kwargs["config_dir"]))
                for c in nsis_build.call_args_list
            ],
            [
                ("installer.nsi", Path("/obj/browser/installer/windows/l10ngen/de")),
                ("stub.nsi", Path("/obj/browser/installer/windows/l10ngen/de")),
            ],
        )
        config_dir = Path("/obj/browser/installer/windows/l10ngen/de")
        common = {
            "topsrcdir": "/src",
            "sfx_stub": "other-licenses/7zstub/firefox/7zSD.Win32.sfx",
            "use_upx": False,
        }
        self.assertEqual(
            [c.kwargs for c in repackage.call_args_list],
            [
                {
                    **common,
                    "tag": "/src/browser/installer/windows/app.tag",
                    "setupexe": str(config_dir / "setup.exe"),
                    "package": "/obj/dist/firefox-156.0a1.de.win64.zip",
                    "output": "/obj/dist/firefox-156.0a1.de.win64.installer.exe",
                    "package_name": "firefox",
                },
                {
                    **common,
                    "tag": "/src/browser/installer/windows/stub.tag",
                    "setupexe": str(config_dir / "setup-stub.exe"),
                    "package": None,
                    "output": "/obj/dist/firefox-156.0a1.de.win64.installer-stub.exe",
                    "package_name": None,
                },
            ],
        )

    def test_l10n_installer_automation(self):
        rc, nsis_build, repackage = self._run(MOZ_AUTOMATION="1")

        self.assertEqual(rc, 0)
        self.assertEqual(nsis_build.call_count, 2)
        repackage.assert_not_called()


if __name__ == "__main__":
    mozunit.main()
