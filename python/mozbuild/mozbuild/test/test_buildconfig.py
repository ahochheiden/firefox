# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import subprocess
import sys
import tempfile
import unittest

import buildconfig
import mozpack.path as mozpath
from mozfile import json
from mozunit import main

SCRIPT = """
import os
import sys
import buildconfig
print(buildconfig.topobjdir)
print(buildconfig.topsrcdir)
print("mozbuild.backend.configenvironment" in sys.modules)
print(buildconfig.substs is buildconfig.partial_config.substs)
print(buildconfig.defines is buildconfig.partial_config.defines)
print(buildconfig.get_dependencies == buildconfig.partial_config.get_dependencies)
print("mozbuild.base" in sys.modules)
print(hasattr(buildconfig, "missing"))
os.chdir(sys.argv[1])
print(buildconfig.config.topobjdir)
"""


class TestBuildConfig(unittest.TestCase):
    def test_buildconfig_objdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            objdir = os.path.join(tmp, "objdir")
            cwd = os.path.join(objdir, "a", "b")
            other = os.path.join(tmp, "other")
            os.makedirs(cwd)
            os.mkdir(other)
            with open(os.path.join(objdir, "mozinfo.json"), "w") as fh:
                json.dump({"topsrcdir": buildconfig.topsrcdir}, fh)
            output = subprocess.check_output(
                [sys.executable, "-c", SCRIPT, other], cwd=cwd, text=True
            )
        self.assertEqual(
            output.splitlines(),
            [
                mozpath.normsep(objdir),
                buildconfig.topsrcdir,
                "False",
                "True",
                "True",
                "True",
                "False",
                "False",
                mozpath.normsep(objdir),
            ],
        )


if __name__ == "__main__":
    main()
