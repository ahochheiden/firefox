# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import sys

import buildconfig
import mozpack.path as mozpath
from mozpack.archive import create_tar_gz_from_files
from mozpack.files import BaseFile

from mozbuild.action import rust_artifact_hashes
from mozbuild.generated_sources import get_generated_sources
from mozbuild.packaging import configured_package_paths


def main(argv):
    paths = configured_package_paths(
        substs=buildconfig.substs, topobjdir=buildconfig.topobjdir, environ=os.environ
    )
    outputfile = mozpath.join(paths.pkg_output_dir, paths.generated_source_file_package)

    objdir_abspath = mozpath.abspath(buildconfig.topobjdir)

    def is_valid_entry(entry):
        if isinstance(entry[1], BaseFile):
            entry_abspath = mozpath.abspath(entry[1].path)
        else:
            entry_abspath = mozpath.abspath(entry[1])
        if not entry_abspath.startswith(objdir_abspath):
            print(
                f"Warning: omitting generated source [{entry_abspath}] from archive",
                file=sys.stderr,
            )
            return False
        # We allow gtest-related files not to be present when not linking gtest
        # during the compile.
        if (
            "LINK_GTEST_DURING_COMPILE" not in buildconfig.substs
            and "/gtest/" in entry_abspath
            and not os.path.exists(entry_abspath)
        ):
            print(
                f"Warning: omitting non-existing file [{entry_abspath}] from archive",
                file=sys.stderr,
            )
            return False
        return True

    files = dict(filter(is_valid_entry, get_generated_sources()))
    with open(outputfile, "wb") as fh:
        create_tar_gz_from_files(fh, files, compresslevel=5)

    # Only the builds compared by taskcluster/kinds/diffoscope/reproducible.yml
    # set MOZ_RUST_ARTIFACT_HASHES.
    if os.environ.get("MOZ_RUST_ARTIFACT_HASHES"):
        return rust_artifact_hashes.main([])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
