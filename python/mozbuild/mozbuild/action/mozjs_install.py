# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

# Mozilla/Gecko/Firefox mostly doesn't concern itself with defining a sensible
# install target, because it's shipping primarily packaged builds.  And even if
# it did, those builds wouldn't really have reason to include header files.  So
# we have to install public headers ourselves.
#
# The overall directory structure of the installed headers looks like so:
#
#   $(includedir)/
#      $(JS_LIBRARY_NAME)/
#        jsapi.h, jspubtd.h, etc. (all of EXPORTS)
#        js/
#          js/public/* headers (all are public)
#        ds/
#          js/src/ds/* public headers
#        gc/
#          js/src/gc/* public headers
#        mozilla/
#          mfbt headers

import argparse
import os
import shutil
import subprocess
import sys

import buildconfig
import mozpack.path as mozpath

from mozbuild.action.process_install_manifest import process_manifest

# Install generated headers that the install manifest doesn't copy.
GENERATED_HEADERS = (
    ("js/src/js-config.h", ""),
    ("mozglue/baseprofiler/public/ProfilingCategoryList.h", "mozilla"),
    ("js/public/PrefsGenerated.h", "js"),
)
INTL_GENERATED_HEADERS = (
    ("js/src/builtin/intl/collator_glue/collator_glue.h", "mozilla/intl"),
    ("intl/bidi/unicode_bidi_ffi_generated.h", "mozilla/intl"),
)


def install_plan(substs, topobjdir, destdir):
    name = substs["JS_LIBRARY_NAME"]
    version = substs["MOZJS_MAJOR_VERSION"]
    libdir = destdir + substs["libdir"]
    bindir = destdir + substs["bindir"]
    includedir = mozpath.join(destdir + substs["includedir"], name)

    def objdir(path):
        return mozpath.join(topobjdir, path)

    # Install versioned files, for parallel installability in Linux
    # distributions.
    before = [
        (
            objdir("js/src/build/js.pc"),
            mozpath.join(libdir, "pkgconfig", f"{name}.pc"),
            0o755,
        )
    ]
    headers = GENERATED_HEADERS
    if substs.get("JS_HAS_INTL_API"):
        headers += INTL_GENERATED_HEADERS
    before += [
        (objdir(src), mozpath.join(includedir, subdir, mozpath.basename(src)), 0o644)
        for src, subdir in headers
    ]

    after = [
        (
            objdir("js/src/build/js-config"),
            mozpath.join(bindir, f"js{version}-config"),
            0o755,
        )
    ]
    static_library = f"{substs.get('LIB_PREFIX', '')}js_static.{substs['LIB_SUFFIX']}"
    after.append((
        objdir(f"js/src/build/{static_library}"),
        mozpath.join(libdir, f"{static_library}js"),
        0o755,
    ))
    shared_library = None
    if substs.get("JS_SHARED_LIBRARY"):
        dll = f"{substs.get('DLL_PREFIX', '')}{name}{substs.get('DLL_SUFFIX', '')}"
        shared_library = mozpath.join(libdir, dll)
        after.append((objdir(f"dist/bin/{dll}"), shared_library, 0o755))
        if suffix := substs.get("IMPORT_LIB_SUFFIX"):
            lib = f"{substs.get('LIB_PREFIX', '')}{name}.{suffix}"
            after.append((
                objdir(f"js/src/build/{lib}"),
                mozpath.join(libdir, lib),
                0o755,
            ))
    if not substs.get("JS_DISABLE_SHELL"):
        program = f"js{substs.get('BIN_SUFFIX', '')}"
        after.append((
            objdir(f"dist/bin/{program}"),
            mozpath.join(bindir, f"js{version}{substs.get('BIN_SUFFIX', '')}"),
            0o755,
        ))
    return before, after, shared_library


def _copy(src, dest, mode):
    os.makedirs(mozpath.dirname(dest), exist_ok=True)
    if os.path.lexists(dest):
        os.remove(dest)
    shutil.copy2(src, dest)
    os.chmod(dest, mode)


def mozjs_install(substs, topobjdir, destdir):
    before, after, shared_library = install_plan(substs, topobjdir, destdir)
    manifest = mozpath.join(topobjdir, "_build_manifests/install/dist_include")
    if missing := [
        src
        for src in [s for s, _, _ in before + after] + [manifest]
        if not os.path.exists(src)
    ]:
        print(
            f"Missing install inputs: {', '.join(missing)}. Run `./mach build` first.",
            file=sys.stderr,
        )
        return 1

    for copy in before:
        _copy(*copy)
    process_manifest(
        mozpath.join(destdir + substs["includedir"], substs["JS_LIBRARY_NAME"]),
        [manifest],
        track=mozpath.join(topobjdir, "js/src/build/install_dist_include.track"),
        no_symlinks=True,
    )
    for copy in after:
        _copy(*copy)

    # Use install_name_tool to set the install_name properly for standalone
    # installed libraries on macOS.
    if shared_library and substs.get("OS_ARCH") == "Darwin":
        try:
            subprocess.check_call([
                substs["INSTALL_NAME_TOOL"],
                "-id",
                mozpath.join(substs["libdir"], mozpath.basename(shared_library)),
                shared_library,
            ])
        except subprocess.CalledProcessError as e:
            return e.returncode
    return 0


def main(argv):
    argparse.ArgumentParser(
        description="Install a standalone SpiderMonkey build under $DESTDIR."
    ).parse_args(argv)
    return mozjs_install(
        buildconfig.substs, buildconfig.topobjdir, os.environ.get("DESTDIR", "")
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
