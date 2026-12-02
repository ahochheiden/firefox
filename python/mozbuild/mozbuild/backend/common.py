# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import glob
import itertools
import json
import os
import pathlib
from collections import defaultdict
from operator import itemgetter
from typing import NamedTuple, Optional

import mozpack.path as mozpath

from mozbuild.backend.base import BuildBackend
from mozbuild.dirutils import mkdir
from mozbuild.frontend.context import AbsolutePath, ObjDirPath, Path
from mozbuild.frontend.data import (
    BaseLibrary,
    BaseProgram,
    BaseRustLibrary,
    BaseRustProgram,
    ComputedFlags,
    ConfigFileSubstitution,
    Exports,
    FinalTargetPreprocessedFiles,
    GeneratedFile,
    HostLibrary,
    HostRustLibrary,
    HostSimpleProgram,
    HostSources,
    IPDLCollection,
    JsShellArchive,
    LegacyRunTests,
    LocalizedFiles,
    LocalizedPreprocessedFiles,
    MacOSBundle,
    Program,
    RustTests,
    SandboxedWasmLibrary,
    SharedLibrary,
    SimpleProgram,
    Sources,
    StaticLibrary,
    UnifiedSources,
    WebIDLCollection,
    XPCOMComponentManifests,
    XPIArchive,
    XPIDLModule,
)
from mozbuild.frontend.l10n_manifest import (
    L10nManifestContext,
    build_l10n_manifest_from_substs,
    write_l10n_manifest,
)
from mozbuild.frontend.reader import SandboxValidationError
from mozbuild.licenses import LicenseCollection, LicenseError
from mozbuild.packaging import CHROME_STAGE_DIR
from mozbuild.rust_commands import (
    CARGO_CONFIG,
    CARGO_SPEC_FILES,
    RUST_EXCLUDED_FLAG_CATEGORIES,
    CargoCommand,
    cargo_spec,
)


def configured_defines(environment):
    """The defines a preprocessed install carries beyond its own declaration.

    Recording them on the entry tells the install what to preprocess with, and
    makes a changed define rebuild the files it applies to.
    """
    return {**environment.defines, "AB_CD": environment.substs["MOZ_UI_LOCALE"]}


def _preprocessor_defines(declared, configured):
    """The defines as the preprocessor receives them from a command line.

    A define set to True becomes 1, one set to False is not present at all, and
    a digit valued one is a number.
    """
    defines = {}
    # A configured define wins over one that the declaring moz.build sets.
    for name, value in {**(declared or {}), **configured}.items():
        if value is False:
            continue
        if value is True:
            defines[name] = 1
        elif isinstance(value, str) and value.isdigit():
            defines[name] = int(value)
        else:
            defines[name] = value
    return defines


def preprocess_entry(
    source,
    install_target,
    dest,
    basename,
    depdir,
    declared,
    configured,
    localized=False,
):
    """Describe one preprocessed file: its source, its destination, its
    dependency file, and what to preprocess it with.

    Both backends have to agree on the marker and on where the dependency file
    goes, or the same declaration would preprocess differently depending on who
    installed it.
    """
    entry = {
        "source": source,
        "dest": mozpath.join(dest, basename),
        "deps": mozpath.join(depdir, install_target, dest, f"{basename}.pp"),
        "defines": _preprocessor_defines(declared, configured),
    }
    if basename.endswith(".css"):
        entry["marker"] = "%"
    if localized:
        # A localized file may contain no preprocessor directive at all,
        # so the missing directive warning is silenced.
        entry["silence_missing_directive_warnings"] = True
    return entry


def add_preprocess_entry(
    manifest,
    source,
    install_target,
    dest,
    basename,
    depdir,
    declared,
    configured,
    localized=False,
):
    """Describe a preprocessed install to the manifest installing it."""
    manifest.add_preprocess(
        **preprocess_entry(
            source,
            install_target,
            dest,
            basename,
            depdir,
            declared,
            configured,
            localized,
        )
    )


def objdir_preprocess_entries(obj, depdir, configured):
    """The file and the preprocessing of each ``OBJDIR_PP_FILES`` entry, with
    destinations relative to the object directory."""
    for path, files in obj.files.walk():
        for f in files:
            yield (
                f,
                preprocess_entry(
                    f.full_path,
                    obj.install_target,
                    path,
                    FinalTargetPreprocessedFiles.get_obj_basename(f),
                    depdir,
                    obj.defines.defines if obj.defines else None,
                    configured,
                ),
            )


CPP_UNIT_TESTS_INSTALL_TARGET = "dist/cppunittests"


class CompileDescription(NamedTuple):
    """What compiles one kind of source, and with which flags.

    ``compiler`` and ``depend_flags`` name config values. ``flag_sets`` names
    the computed flag sets of the directory, in command line order. ``pgo``
    tells whether the ``PGO_CFLAGS`` set of the directory follows them, unless
    the source opts out, and ``color`` whether ``MOZ_COLOR_CFLAGS`` from the
    environment does.
    """

    compiler: str
    flag_sets: tuple
    pgo: bool = False
    depend_flags: Optional[str] = None
    color: bool = False


COMPILE_DESCRIPTIONS = {
    ("host", ".c"): CompileDescription(
        "HOST_CC", ("HOST_CFLAGS",), depend_flags="HOST_DEPEND_CFLAGS"
    ),
    ("host", ".cpp"): CompileDescription(
        "HOST_CXX", ("HOST_CXXFLAGS",), depend_flags="HOST_DEPEND_CFLAGS"
    ),
    ("target", ".S"): CompileDescription("AS", ("SFLAGS",)),
    ("target", ".c"): CompileDescription(
        "CC", ("CFLAGS",), True, "DEPEND_CFLAGS", True
    ),
    ("target", ".cpp"): CompileDescription(
        "CXX", ("CXXFLAGS",), True, "DEPEND_CFLAGS", True
    ),
    ("target", ".m"): CompileDescription(
        "CC", ("CFLAGS", "CMFLAGS"), True, "DEPEND_CFLAGS", True
    ),
    ("target", ".mm"): CompileDescription(
        "CXX", ("CXXFLAGS", "CMMFLAGS"), True, "DEPEND_CFLAGS", True
    ),
    ("target", ".s"): CompileDescription("AS", ("ASFLAGS",)),
    ("wasm", ".c"): CompileDescription(
        "WASM_CC", ("WASM_CFLAGS",), depend_flags="DEPEND_CFLAGS", color=True
    ),
    ("wasm", ".cpp"): CompileDescription(
        "WASM_CXX", ("WASM_CXXFLAGS",), depend_flags="DEPEND_CFLAGS", color=True
    ),
}


def compile_description(kind, canonical_suffix):
    """The ``CompileDescription`` of the ``kind`` ("target", "host" or "wasm")
    sources with ``canonical_suffix``, or None when the build compiles none."""
    return COMPILE_DESCRIPTIONS.get((kind, canonical_suffix))


class LinkDescription(NamedTuple):
    """Which flag sets one kind of link takes, in command line order.

    ``linker_flag_sets`` come first, and only when the build runs the linker
    itself. When the compiler driver runs a target link, the driver also takes
    the ``C_LDFLAGS`` or ``CXX_LDFLAGS`` set of the directory.
    """

    flag_sets: tuple
    linker_flag_sets: tuple = ()


LINK_DESCRIPTIONS = {
    "host_program": LinkDescription(
        ("HOST_LDFLAGS",), ("WIN32_EXE_LDFLAGS", "HOST_LINKER_LIBPATHS")
    ),
    "host_shared_library": LinkDescription(
        ("HOST_LDFLAGS",), ("HOST_LINKER_LIBPATHS",)
    ),
    "program": LinkDescription((
        "WIN32_EXE_LDFLAGS",
        "LDFLAGS",
        "PROGRAM_LDFLAGS",
        "MOZ_PROGRAM_LDFLAGS",
    )),
    "shared_library": LinkDescription((
        "DSO_LDOPTS",
        "RELRHACK_LDFLAGS",
        "LDFLAGS",
        "EXTRA_DSO_LDOPTS",
    )),
}


def link_flag_sets(kind, substs):
    """The flag sets the ``kind`` of link ("program", "shared_library",
    "host_program" or "host_shared_library") takes in this configuration, in
    command line order."""
    description = LINK_DESCRIPTIONS[kind]
    prefix = "HOST_" if kind.startswith("host_") else ""
    if (substs.get(f"{prefix}CC_TYPE"), substs.get(f"{prefix}OS_ARCH")) == (
        "clang-cl",
        "WINNT",
    ):
        return description.linker_flag_sets + description.flag_sets
    return description.flag_sets


def _package_configured(mode):
    return lambda substs: (
        "mozbuild.action.package_configured",
        f"--mode={mode}",
        f"--ab-cd={substs['MOZ_UI_LOCALE']}",
    )


TARGET_ACTIONS = {
    "package-tests": lambda substs: (
        "mozbuild.action.package_tests",
        f"--ab-cd={substs['MOZ_UI_LOCALE']}",
    ),
    "buildsymbols": lambda substs: ("mozbuild.action.package_symbols",),
    "uploadsymbols": lambda substs: ("mozbuild.action.package_symbols", "--upload"),
    "package-generated-sources": lambda substs: (
        "mozbuild.action.package_generated_sources",
    ),
    "check": lambda substs: ("mozbuild.action.check_tests",),
    "package": _package_configured("package"),
    "upload": lambda substs: (
        "mozbuild.action.package_upload",
        f"--ab-cd={substs['MOZ_UI_LOCALE']}",
    ),
    "stage-package": _package_configured("stage"),
    "install": _package_configured("install"),
    "package-compare": lambda substs: ("mozbuild.action.package_compare",),
    "mozjs-install": lambda substs: ("mozbuild.action.mozjs_install",),
}


class LocaleRepackDescription(NamedTuple):
    """Where the repack of one locale reads and writes, and how the build
    packages it.

    ``config`` is relative to the top source directory and every other path to
    the object directory. ``listing`` and the stamps mark the three steps that
    scan, merge and stage the locale. ``merge_tree`` holds the merged sources,
    ``xpi_stage`` the staged locale, ``l10n_stage`` the repackaged application
    and ``chrome_stage`` the chrome of the locale alone, under
    ``chrome_prefix``, for a multi locale build. ``packaging`` names the
    packaging steps of this build, in order. ``nsis_stamp`` is the staged
    installer the repackaged archive also needs, or None.
    """

    locale: str
    config: str
    listing: str
    merge_stamp: str
    stage_stamp: str
    merge_tree: str
    xpi_stage: str
    l10n_stage: str
    chrome_stage: str
    chrome_prefix: str
    langpack_metadata: str
    langpack_includes: tuple
    packaging: tuple
    nsis_stamp: Optional[str]


def locale_repack_description(obj):
    """The ``LocaleRepackDescription`` of the ``LocaleRepack`` ``obj``."""
    substs = obj.config.substs
    locale = obj.locale
    merge_tree = mozpath.join(obj.relobjdir, "merge-dir", locale)
    packaging = ()
    if substs.get("MOZ_WIDGET_TOOLKIT") != "android":
        packaging = ("langpack", "repackage-zip")
        if substs.get("OS_ARCH") == "WINNT":
            packaging += ("package-win32-installer",)
    return LocaleRepackDescription(
        locale=locale,
        config=mozpath.relpath(obj.l10n_toml.full_path, obj.topsrcdir),
        listing=mozpath.join(obj.relobjdir, f"{locale}.l10n-listing"),
        merge_stamp=mozpath.join(obj.relobjdir, f"{locale}.merge.stamp"),
        stage_stamp=mozpath.join(obj.relobjdir, f"{locale}.stage.stamp"),
        merge_tree=merge_tree,
        xpi_stage=f"dist/xpi-stage/locale-{locale}",
        l10n_stage=f"dist/l10n-stage/{locale}",
        chrome_stage=f"dist/{CHROME_STAGE_DIR}/locale-{locale}",
        chrome_prefix=substs["MOZ_PKG_RESPATH"]
        if substs.get("MOZ_PKG_MANIFEST")
        else "bin",
        langpack_metadata=mozpath.join(
            merge_tree, obj.relsrcdir.replace("/locales", ""), "langpack-metadata.ftl"
        ),
        langpack_includes=(
            "chrome",
            "localization",
            *substs.get("MOZ_PKG_LANGPACK_SUBDIRS", []),
        ),
        packaging=packaging,
        nsis_stamp=mozpath.join(
            substs["MOZ_BUILD_APP"], "installer", "windows", "nsis-stage.stamp"
        )
        if substs.get("MAKENSISU")
        else None,
    )


def symbols_handling(obj):
    """What the build does with the debug symbols of a binary: "copy" its
    ``.pdb`` to the install target of the binary, "dump" its crash reporter
    symbols, or None."""
    if not obj.dump_syms:
        return None
    substs = obj.config.substs
    if substs.get("MOZ_COPY_PDBS"):
        return "copy"
    if substs.get("MOZ_CRASHREPORTER"):
        return "dump"
    return None


def unit_test_pdb_install_target(obj):
    """Where the build also copies the ``.pdb`` of a C++ unit test, relative
    to the object directory, or None when it copies none."""
    if obj.is_unit_test and obj.config.substs.get("MOZ_COPY_PDBS"):
        return CPP_UNIT_TESTS_INSTALL_TARGET
    return None


def linkable_install_target(obj):
    """Where the build installs a copy of what a linkable produces, relative to
    the object directory, or None when it installs none.

    That is a simple or Rust program, the import library of a shared library,
    or a static library archive. A C++ unit test is also installed in
    ``CPP_UNIT_TESTS_INSTALL_TARGET``.
    """
    if isinstance(obj, (SimpleProgram, HostSimpleProgram, BaseRustProgram)):
        if not obj.installed:
            return None
        return obj.install_target
    if isinstance(obj, SharedLibrary):
        if obj.config.substs.get("OS_ARCH") != "WINNT" or not obj.installed:
            return None
        subdir = obj._context["DIST_SUBDIR"]
        return mozpath.join("dist/lib", subdir) if subdir else "dist/lib"
    if isinstance(obj, StaticLibrary):
        if obj.build_static_lib_archive and obj._context.get("DIST_INSTALL"):
            return "dist/lib"
    return None


def pattern_link_parts(source):
    """Split a wildcard source into the directory to search and the pattern.

    The search root ends at the first component carrying a wildcard, so what
    the pattern matches is the path below the destination.
    """
    parts = mozpath.split(source)
    for i, part in enumerate(parts):
        if "*" in part:
            return "/".join(parts[:i]), "/".join(parts[i:])
    raise ValueError(f"{source} has no wildcard to split on")


def pattern_link_dest(source, install_dir):
    """Where a wildcard's matches land under an install directory.

    When the destination's basename differs from the pattern's, the destination
    names the directory the matches go in. Otherwise the matched path already
    supplies the basename.
    """
    if source.target_basename != mozpath.basename(source.full_path):
        return mozpath.join(install_dir, source.target_basename)
    return install_dir


PREBUILT_LIBRARY_SUFFIXES = (".dll", ".dylib", ".so")


def file_installs(obj, files):
    """Describe where each entry of a ``*_FILES`` declaration is installed, as
    ``(kind, source, dest)`` with ``dest`` relative to the object directory.

    ``kind`` is one of:

    - ``link``: ``source`` is a file from the source tree, installed as is.
    - ``pattern``: ``source`` is the ``(base, pattern)`` of a wildcard, and
      ``dest`` is the directory its matches go in.
    - ``prebuilt``: ``source`` is a shared library, or its debug information,
      that comes from outside the build. A library, which is a file with one
      of the ``PREBUILT_LIBRARY_SUFFIXES``, is checked with
      ``check_binary --prebuilt`` once it is installed.
    - ``built``: ``source`` is a file the build produces.

    An artifact build installs nothing in ``dist/include``.
    """
    # Exports are not interesting to artifact builds.
    if obj.config.substs.get("MOZ_ARTIFACT_BUILDS") and mozpath.basedir(
        obj.install_target, ("dist/include",)
    ):
        return
    localized = isinstance(obj, LocalizedFiles)
    for path, walk_files in files.walk():
        dest_dir = mozpath.join(obj.install_target, path)
        for f in walk_files:
            dest = mozpath.join(dest_dir, f.target_basename)
            if isinstance(f, ObjDirPath):
                yield "built", f, dest
            elif "*" in f:
                if localized or f.startswith("/") or isinstance(f, AbsolutePath):
                    # A rooted pattern names the directory to search, so
                    # what it matches is the path below the destination.
                    yield (
                        "pattern",
                        pattern_link_parts(f.full_path),
                        pattern_link_dest(f, dest_dir),
                    )
                else:
                    # A srcdir-relative pattern keeps the directories it
                    # matched, so `foo/**` installs under `<dest>/foo`.
                    yield "pattern", (f.srcdir, f), dest_dir
            elif isinstance(f, AbsolutePath) and not localized:
                if not f.full_path.lower().endswith((
                    *PREBUILT_LIBRARY_SUFFIXES,
                    ".pdb",
                )):
                    raise Exception(
                        "Absolute paths installed to FINAL_TARGET_FILES must"
                        " only be shared libraries or associated debug"
                        " information."
                    )
                yield "prebuilt", f, dest
            else:
                yield "link", f, dest


INSTALL_MANIFEST_BASES = ("dist/bin", "dist/xpi-stage", "_tests", "dist/include")


def install_manifest_base(install_target, localized=False):
    """The directory, relative to the object directory, whose install manifest
    describes what is installed in ``install_target``."""
    bases = ("dist/bin",) if localized else INSTALL_MANIFEST_BASES
    if not (base := mozpath.basedir(install_target, bases)):
        raise Exception(
            f"Cannot install {'localized files ' if localized else ''}to "
            f"{install_target}"
        )
    return base


def add_file_installs(manifests, obj, files):
    """Describe a ``*_FILES`` declaration to the install manifest of its base.

    ``manifests`` maps the name of each manifest to its ``InstallManifest``.
    Yields ``(kind, source, dest)``, as ``file_installs`` does, for each
    ``built`` and ``prebuilt`` entry. The backend has to produce or install
    those, because the manifest of a declaration that is not localized only
    expects them to exist.

    A locale other than the source one is staged from the merge tree by the
    locale staging action, so what a localized declaration installs here reads
    from the source tree and is described the same way as any other install.
    """
    localized = isinstance(obj, LocalizedFiles)
    base = install_manifest_base(obj.install_target, localized)
    for kind, source, dest in file_installs(obj, files):
        manifest = manifests[base.replace("/", "_")]
        manifest_dest = dest[len(base) + 1 :]
        if kind == "pattern":
            manifest.add_pattern_link(*source, manifest_dest)
        elif localized:
            if kind == "built":
                yield kind, source, dest
            manifest.add_link(source.full_path, mozpath.normpath(manifest_dest))
        elif kind == "link":
            manifest.add_link(source.full_path, manifest_dest)
        else:
            manifest.add_optional_exists(manifest_dest)
            yield kind, source, dest


def add_preprocessed_file_installs(manifests, obj, files, depdir, configured):
    """Describe a ``*_PP_FILES`` declaration to the install manifest of its
    base. ``manifests`` maps the name of each manifest to its
    ``InstallManifest``."""
    localized = isinstance(obj, LocalizedPreprocessedFiles)
    base = install_manifest_base(obj.install_target, localized)
    manifest = manifests[base.replace("/", "_")]
    reltarget = mozpath.relpath(obj.install_target, base)
    for path, walk_files in files.walk():
        for f in walk_files:
            add_preprocess_entry(
                manifest,
                f.full_path,
                obj.install_target,
                mozpath.join(reltarget, path),
                FinalTargetPreprocessedFiles.get_obj_basename(f),
                depdir,
                obj.defines.defines if obj.defines else None,
                configured,
                localized,
            )


def generated_file_tracking_paths(first_output, depdir):
    """The dependency file and the stub of a ``GeneratedFile``, named after its
    first output."""
    # The stub target file needs to go in MDDEPDIR so that it doesn't
    # get written into generated Android resource directories, breaking
    # Gradle tooling and/or polluting the Android packages.
    directory = mozpath.join(mozpath.dirname(first_output), depdir)
    basename = mozpath.basename(first_output)
    return (
        mozpath.join(directory, f"{basename}.pp"),
        mozpath.join(directory, f"{basename}.stub"),
    )


def generated_file_is_built(obj, is_artifact_build):
    """Whether a build runs the script of a ``GeneratedFile`` on its own."""
    # If we are doing an artifact build, we don't run compiler, so
    # we can skip generated files that are needed during compile,
    # or let the rule run as the result of something depending on
    # it.
    return (
        not (obj.required_before_compile or obj.required_during_compile)
        or not is_artifact_build
    )


def file_generate_args(obj, output, dep_file, stub, inputs, flags, locale):
    """The arguments of the ``file_generate`` action for a ``GeneratedFile``,
    in the order the action reads them.

    The caller passes the paths, the flags and the locale the way its own
    build files spell them.
    """
    return [
        *([f"--locale={locale}"] if obj.localized else []),
        obj.script,
        obj.method,
        output,
        dep_file,
        stub,
        *inputs,
        *flags,
    ]


def add_test_installs(install_manifest, obj):
    """Add what a test manifest installs to the install manifest of test files."""
    # Don't allow files to be defined multiple times unless it is allowed.
    # We currently allow duplicates for non-test files or test files if
    # the manifest is listed as a duplicate.
    for source, (dest, is_test) in obj.installs.items():
        try:
            install_manifest.add_link(source, dest)
        except ValueError:
            if not obj.dupe_manifest and is_test:
                raise

    for base, pattern, dest in obj.pattern_installs:
        try:
            install_manifest.add_pattern_link(base, pattern, dest)
        except ValueError:
            if not obj.dupe_manifest:
                raise

    for dest in obj.external_installs:
        try:
            install_manifest.add_optional_exists(dest)
        except ValueError:
            if not obj.dupe_manifest:
                raise


def record_chrome_manifest_entry(entries, obj):
    """Collect a registration under the manifest it is written to.

    A manifest other than the install target's own chrome.manifest is reached
    through a `manifest` line in that file, so that line is recorded as well.
    """
    top_level = mozpath.join(obj.install_target, "chrome.manifest")
    if obj.path != top_level:
        entries[top_level].add(
            f"manifest {mozpath.relpath(obj.path, obj.install_target)}"
        )
    entries[obj.path].add(str(obj.entry))


def chrome_manifest_contents(entries):
    """Each chrome manifest with the content its registrations make."""
    for target, lines in sorted(entries.items()):
        yield target, "".join(f"{line}\n" for line in sorted(lines))


def add_chrome_manifests(manifests, entries):
    """Install every chrome manifest from the registrations it holds."""
    for target, content in chrome_manifest_contents(entries):
        base = install_manifest_base(target)
        manifests[base.replace("/", "_")].add_content(
            content, mozpath.relpath(target, base)
        )


def add_generated_headers(manifests, headers):
    """Tell the install manifest of ``dist/include`` which headers a code
    generator writes there. ``headers`` are relative to ``dist/include``."""
    for header in headers:
        manifests["dist_include"].add_optional_exists(header)


def add_test_support_file(manifests, obj):
    # Ensure test support programs and libraries are tracked by an
    # install manifest for the benefit of the test packager.
    if not obj.install_target.startswith("_tests"):
        return

    dest_basename = None
    if isinstance(obj, BaseLibrary):
        dest_basename = obj.lib_name
    elif isinstance(obj, BaseProgram):
        dest_basename = obj.program
    if dest_basename is None:
        return

    manifests["_tests"].add_optional_exists(
        mozpath.join(obj.install_target[len("_tests") + 1 :], dest_basename)
    )


def macos_bundle_spec(obj, topobjdir):
    context = obj._context
    spec = obj.bundle

    resolved = {
        "bundle": Path(context, spec["bundle"]).full_path,
        "lproj": spec["lproj"],
        "binaries": [],
        "extra_files": [],
        "moves": [list(m) for m in spec["moves"]],
        "pkginfo": spec["pkginfo"],
        "copies": [Path(context, c).full_path for c in spec["copies"]],
    }
    inputs = []
    if spec["skeleton"]:
        resolved["skeleton"] = Path(context, spec["skeleton"]).full_path
    for key in ("info_plist", "strings"):
        if value := spec[key]:
            path = Path(context, value)
            resolved[key] = path.full_path
            inputs.append(path)
    for key in ("binaries", "extra_files"):
        for source, dest in spec[key]:
            path = Path(context, source)
            resolved[key].append([path.full_path, dest])
            inputs.append(path)
    if spec["stage"]:
        resolved["stage"] = Path(context, spec["stage"]).full_path
        macos_files = Path(context, spec["macos_files"])
        macos_copy_files = Path(context, spec["macos_copy_files"])
        resolved["macos_files"] = macos_files.full_path
        resolved["macos_copy_files"] = macos_copy_files.full_path
        inputs.append(macos_files)
        inputs.append(macos_copy_files)

    # Bundles in one directory can share a basename (the same `.app` built
    # into different locations), so key the spec on the objdir-relative path.
    spec_id = (
        mozpath
        .relpath(resolved["bundle"], topobjdir)
        .replace("/", "_")
        .replace(" ", "")
    )
    return resolved, inputs, f"{spec_id}.bundle.json"


class XPIDLManager:
    """Helps manage XPCOM IDLs in the context of the build system."""

    relobjdir = "config/makefiles/xpidl"

    class Module:
        def __init__(self):
            self.idl_files = set()
            self.directories = set()
            self._stems = set()

        def add_idls(self, idls):
            self.idl_files.update(idl.full_path for idl in idls)
            self.directories.update(mozpath.dirname(idl.full_path) for idl in idls)
            self._stems.update(
                mozpath.splitext(mozpath.basename(idl))[0] for idl in idls
            )

        def stems(self):
            return iter(self._stems)

    def __init__(self, config):
        self.config = config
        self.topsrcdir = config.topsrcdir
        self.topobjdir = config.topobjdir

        self._idls = set()
        self.modules = defaultdict(self.Module)

    def link_module(self, module):
        """Links an XPIDL module with with this instance."""
        for idl in module.idl_files:
            basename = mozpath.basename(idl.full_path)

            if basename in self._idls:
                raise Exception(f"IDL already registered: {basename}")
            self._idls.add(basename)

        self.modules[module.name].add_idls(module.idl_files)

    def idl_stems(self):
        """Return an iterator of stems of the managed IDL files.

        The stem of an IDL file is the basename of the file with no .idl extension.
        """
        return itertools.chain(*[m.stems() for m in self.modules.values()])


class BinariesCollection:
    """Tracks state of binaries produced by the build."""

    def __init__(self):
        self.shared_libraries = []
        self.programs = []


class CommonBackend(BuildBackend):
    """Holds logic common to all build backends."""

    def _init(self):
        self._idl_manager = XPIDLManager(self.environment)
        self._binaries = BinariesCollection()
        self._configs = set()
        self._generated_sources = set()
        self._l10n_manifest_data = []
        self._licenses = LicenseCollection()
        self._traversed_dirs = set()
        self._xpi_archives = []
        self._computed_flags = defaultdict(list)
        # Collect Rust edges until all per directory flags are available.
        self._rust_libraries_for_spec = []
        self._rust_programs_for_spec = defaultdict(list)
        self._rust_tests_for_spec = []
        self._check_tests = []
        self._macos_bundles = []
        self._macos_bundle_specs = {}

    def _computed_flag_list(self, relobjdir, var, exclude=()):
        """Return all values for a computed flag in one directory, without the
        categories in `exclude`."""
        out = []
        for cf in self._computed_flags.get(relobjdir, ()):
            out.extend(dict(cf.get_flags(exclude)).get(var, []))
        return out

    def _rust_computed_flags(self, relobjdir):
        def flags(var):
            return self._computed_flag_list(
                relobjdir, var, exclude=RUST_EXCLUDED_FLAG_CATEGORIES
            )

        return {
            "computed_cflags": flags("CFLAGS"),
            "computed_cxxflags": flags("CXXFLAGS"),
            "computed_host_cflags": flags("HOST_CFLAGS"),
            "computed_host_cxxflags": flags("HOST_CXXFLAGS"),
            "link_flags": flags("LDFLAGS"),
        }

    def _rust_linked_inputs(self, obj):
        """The libraries and extra link dependencies that the Cargo edge of
        `obj` links, relative to the object directory."""
        _, shared_libs, _, static_libs = self._expand_libs(obj)
        paths = [
            lib.import_path.full_path
            for lib in static_libs + shared_libs
            if not isinstance(lib, str)
        ]
        paths += [dep.full_path for dep in getattr(obj, "extra_link_deps", ())]
        return tuple(mozpath.relpath(p, self.environment.topobjdir) for p in paths)

    def _rust_library_command(self, lib, profile_suffix):
        is_host = isinstance(lib, HostRustLibrary)
        return CargoCommand(
            kind="host-library" if is_host else "library",
            manifest_path=mozpath.normsep(lib.cargo_file),
            names=(lib.lib_name,),
            outputs=(
                mozpath.relpath(lib.import_path.full_path, self.environment.topobjdir),
            ),
            inputs=(CARGO_CONFIG, *self._rust_linked_inputs(lib)),
            features=lib.features or (),
            cargo_profile_suffix=profile_suffix,
            cargo_crate_type=lib.cargo_crate_type,
            lto=not lib.no_lto,
            working_directory=mozpath.normsep(lib.objdir),
            **self._rust_computed_flags(lib.relobjdir),
        )

    def _rust_program_command(self, programs, kind, profile_suffix):
        """Build one Cargo command for all Rust programs of one kind in a directory."""
        first = programs[0]
        objdir = mozpath.normsep(first.objdir)
        rustc_flags = ()
        inputs = (CARGO_CONFIG,)
        # Windows programs link a version resource generated in the object
        # directory.
        if resource := first.resource:
            rustc_flags = ("-C", f"link-arg={objdir}/{resource.res}")
            inputs += (mozpath.join(first.relobjdir, resource.res),)
        return CargoCommand(
            kind=kind,
            manifest_path=mozpath.normsep(first.cargo_file),
            names=tuple(program.name for program in programs),
            outputs=tuple(mozpath.normsep(program.location) for program in programs),
            inputs=tuple(
                dict.fromkeys(
                    itertools.chain(
                        inputs,
                        *(self._rust_linked_inputs(program) for program in programs),
                    )
                )
            ),
            features=first.features or (),
            cargo_profile_suffix=profile_suffix,
            working_directory=objdir,
            rustc_flags=rustc_flags,
            **self._rust_computed_flags(first.relobjdir),
        )

    def _rust_tests_command(self, tests, profile_suffix=""):
        """Build a Cargo test command using the directory's Cargo profile."""
        rustflags = ()
        substs = self.environment.substs
        # Test executables load shared libraries from dist/bin. Outside Windows
        # they use an rpath, and on Linux and Windows `compose_env` also adds
        # dist/bin to the library search path.
        if substs.get("OS_TARGET") != "WINNT":
            dist_bin = mozpath.join(self.environment.topobjdir, "dist", "bin")
            rustflags = ("-C", f"link-arg=-Wl,-rpath,{dist_bin}")
        # Some crates reference Gecko or breakpad functions that their tests
        # never call. `-FORCE:UNRESOLVED` lets every Windows test binary link
        # with unresolved symbols, and a test that calls one crashes.
        elif substs.get("CC_TYPE") == "clang-cl":
            rustflags = ("-C", "link-arg=-FORCE:UNRESOLVED")
        elif substs.get("CC_TYPE") == "clang":  # mingw-clang
            rustflags = ("-C", "link-arg=-Wl,-Xlink=-force:unresolved")
        return CargoCommand(
            kind="test",
            manifest_path=mozpath.normsep(mozpath.join(tests.srcdir, "Cargo.toml")),
            names=tests.names,
            inputs=self._rust_linked_inputs(tests),
            features=tests.features or (),
            cargo_profile_suffix=profile_suffix,
            working_directory=mozpath.normsep(tests.objdir),
            rustflags=rustflags,
            **self._rust_computed_flags(tests.relobjdir),
        )

    def _rust_commands(self):
        """Yield each spec path and Cargo command after collecting directory flags."""
        # Every Rust edge in a directory containing a target library with a custom
        # Cargo profile uses that profile.
        profile_suffixes = {
            lib.relobjdir: lib.cargo_profile_suffix
            for lib in self._rust_libraries_for_spec
            if lib.KIND == "target" and lib.cargo_profile_suffix
        }
        for lib in self._rust_libraries_for_spec:
            command = self._rust_library_command(
                lib, profile_suffixes.get(lib.relobjdir, "")
            )
            path = mozpath.join(lib.objdir, CARGO_SPEC_FILES[command.kind])
            yield (path, command)

        for (relobjdir, kind_attr), programs in self._rust_programs_for_spec.items():
            kind = "program" if kind_attr == "target" else "host-program"
            path = mozpath.join(programs[0].objdir, CARGO_SPEC_FILES[kind])
            command = self._rust_program_command(
                programs, kind, profile_suffixes.get(relobjdir, "")
            )
            yield (path, command)

        for tests in self._rust_tests_for_spec:
            path = mozpath.join(tests.objdir, CARGO_SPEC_FILES["test"])
            command = self._rust_tests_command(
                tests, profile_suffixes.get(tests.relobjdir, "")
            )
            yield (path, command)

    def _write_rust_command(self, path, command):
        spec = cargo_spec(
            command,
            self.environment.substs,
            self.environment.topsrcdir,
            self.environment.topobjdir,
        )
        with self._write_file(path) as fh:
            json.dump(spec, fh, indent=2, sort_keys=True)

    def consume_object(self, obj):
        self._configs.add(obj.config)
        if relsrcdir := getattr(obj, "relsrcdir", None):
            self._traversed_dirs.add(relsrcdir)

        # A duplicate id is only detectable once a second moz.build has been
        # read, so unlike the rest of the license validation this cannot happen
        # in the emitter. Report it the same way the emitter would.
        try:
            consumed = self._licenses.add(obj)
        except LicenseError as error:
            raise SandboxValidationError(str(error), obj._context)
        if consumed:
            self.backend_input_files.update(self._licenses.text_paths)
            return True

        if isinstance(obj, XPIDLModule):
            self._idl_manager.link_module(obj)

        elif isinstance(obj, ConfigFileSubstitution):
            # Do not handle ConfigFileSubstitution for Makefiles. Leave that
            # to other
            if mozpath.basename(obj.output_path) == "Makefile":
                return False
            with self._get_preprocessor(obj) as pp:
                pp.do_include(obj.input_path)
            self.backend_input_files.add(obj.input_path)

        elif isinstance(obj, WebIDLCollection):
            self._handle_webidl_collection(obj)

        elif isinstance(obj, IPDLCollection):
            self._handle_ipdl_collection(obj)

        elif isinstance(obj, XPCOMComponentManifests):
            self._handle_xpcom_collection(obj)

        elif isinstance(obj, UnifiedSources):
            if obj.generated_files:
                self._handle_generated_sources(obj.generated_files)

            # Unified sources aren't relevant to artifact builds.
            if self.environment.is_artifact_build:
                return True

            if obj.have_unified_mapping:
                self._write_unified_files(obj.unified_source_mapping, obj.objdir)
            if hasattr(self, "_process_unified_sources"):
                self._process_unified_sources(obj)

        elif isinstance(obj, ComputedFlags):
            self._computed_flags[obj.relobjdir].append(obj)
            return False

        elif isinstance(obj, XPIArchive):
            self._xpi_archives.append(obj)

        elif isinstance(obj, BaseRustLibrary):
            self._rust_libraries_for_spec.append(obj)
            return False

        elif isinstance(obj, BaseRustProgram):
            self._rust_programs_for_spec[(obj.relobjdir, obj.KIND)].append(obj)
            return False

        elif isinstance(obj, RustTests):
            self._rust_tests_for_spec.append(obj)
            return False

        elif isinstance(obj, LegacyRunTests):
            self._check_tests.extend(self._check_test(obj, test) for test in obj.tests)

        elif isinstance(obj, MacOSBundle):
            self._macos_bundle_specs[obj] = macos_bundle_spec(
                obj, self.environment.topobjdir
            )
            spec, _, spec_name = self._macos_bundle_specs[obj]
            spec_path = mozpath.normsep(mozpath.join(obj.objdir, spec_name))
            with self._write_file(spec_path) as fh:
                json.dump(spec, fh, sort_keys=True, indent=2)
            self._macos_bundles.append({
                "spec": spec_path,
                "stage": bool(obj.bundle["stage"]),
            })
            return False

        elif isinstance(obj, BaseProgram):
            self._binaries.programs.append(obj)
            return False

        elif isinstance(obj, SharedLibrary):
            self._binaries.shared_libraries.append(obj)
            return False

        elif isinstance(obj, SandboxedWasmLibrary):
            self._handle_generated_sources([
                mozpath.join(obj.relobjdir, f"{obj.basename}.h")
            ])
            return False
        elif isinstance(obj, (Sources, HostSources)):
            if obj.generated_files:
                self._handle_generated_sources(obj.generated_files)
            return False
        elif isinstance(obj, GeneratedFile):
            for f in obj.outputs:
                if f == "cbindgen-metadata.json":
                    # FIXME (bug 1865785)
                    #
                    # The content of cbindgen-metadata.json is not sorted and
                    # the order is not consistent across multiple runs.
                    #
                    # Exclude this file in order to avoid breaking the
                    # taskcluster/kinds/diffoscope/reproducible.yml jobs.
                    continue
                fullpath = ObjDirPath(obj._context, "!" + f).full_path
                self._handle_generated_sources([fullpath])
            return False

        elif isinstance(obj, Exports):
            objdir_files = [
                f.full_path
                for path, files in obj.files.walk()
                for f in files
                if isinstance(f, ObjDirPath)
            ]
            if objdir_files:
                self._handle_generated_sources(objdir_files)
            return False

        elif isinstance(obj, FinalTargetPreprocessedFiles):
            for path, files in obj.files.walk():
                for f in files:
                    basename = FinalTargetPreprocessedFiles.get_obj_basename(f)
                    relpath = mozpath.join(obj.install_target, path, basename)
                    self._handle_generated_sources([
                        ObjDirPath(obj._context, "!/" + relpath).full_path
                    ])
            return False

        elif isinstance(obj, JsShellArchive):
            self._process_js_shell_archive(obj)

        elif isinstance(obj, L10nManifestContext):
            self._l10n_manifest_data.append(obj.data)

        else:
            return False

        return True

    def _process_js_shell_archive(self, obj):
        manifest_path = mozpath.join(self.environment.topobjdir, "jsshell-archive.list")
        with self._write_file(manifest_path) as fh:
            for f in obj.files:
                fh.write(f.target_basename + "\n")

    def _write_licenses_json(self):
        """Write the tree's LICENSES declarations for the generator and the SBOM.

        Only licenses reachable in this configuration appear, because an
        unconfigured directory is never traversed.
        """
        path = mozpath.join(self.environment.topobjdir, "licenses.json")
        with self._write_file(path) as fh:
            json.dump(
                {"licenses": self._licenses.records()}, fh, sort_keys=True, indent=2
            )
        # The directories this configuration traverses, for the SBOM to tell a
        # vendored library another platform builds from one this one does, and
        # the Rust libraries and programs it builds by default for the target.
        inputs = {"directories": sorted(self._traversed_dirs)}
        if self.environment.substs.get("COMPILE_ENVIRONMENT"):
            rust = {
                (
                    mozpath.relpath(obj.cargo_file, self.environment.topsrcdir),
                    tuple(sorted(obj.features or ())),
                )
                for obj in itertools.chain(
                    self._rust_libraries_for_spec,
                    *self._rust_programs_for_spec.values(),
                )
                if obj.KIND == "target" and not obj.output_category
            }
            inputs["rust"] = [
                {"cargo_file": cargo_file, "features": list(features)}
                for cargo_file, features in sorted(rust)
            ]
        path = mozpath.join(self.environment.topobjdir, "sbom-inputs.json")
        with self._write_file(path) as fh:
            json.dump(inputs, fh, indent=2)

    def consume_finished(self):
        if len(self._idl_manager.modules):
            self._write_rust_xpidl_summary(self._idl_manager)
            self._handle_idl_manager(self._idl_manager)
            self._handle_xpidl_sources()

        for config in self._configs:
            self.backend_input_files.add(config.source)

        # Write out a machine-readable file describing binaries.
        topobjdir = self.environment.topobjdir
        with self._write_file(mozpath.join(topobjdir, "binaries.json")) as fh:
            d = {
                "shared_libraries": sorted(
                    (s.to_dict() for s in self._binaries.shared_libraries),
                    key=itemgetter("basename"),
                ),
                "programs": sorted(
                    (p.to_dict() for p in self._binaries.programs),
                    key=itemgetter("program"),
                ),
            }
            json.dump(d, fh, sort_keys=True, indent=4)

        self._write_licenses_json()

        # Write out a file listing generated sources.
        with self._write_file(mozpath.join(topobjdir, "generated-sources.json")) as fh:
            d = {"sources": sorted(self._generated_sources)}
            json.dump(d, fh, sort_keys=True, indent=4)

        if self._l10n_manifest_data:
            manifest = build_l10n_manifest_from_substs(
                self.environment.substs, self._l10n_manifest_data
            )
            write_l10n_manifest(manifest, pathlib.Path(topobjdir, "l10n-manifest.json"))

        test_crates = set()
        for path, command in self._rust_commands():
            self._write_rust_command(path, command)
            if command.kind == "test":
                test_crates.update(command.names)

        with self._write_file(mozpath.join(topobjdir, "rust-tests.json")) as fh:
            json.dump({"crates": sorted(test_crates)}, fh, sort_keys=True, indent=2)

        rust_specs = []
        # If --enable-rust-tests has been set, run these as a part of the
        # check step.
        if self.environment.substs.get("MOZ_RUST_TESTS"):
            rust_specs = sorted(
                mozpath.join(tests.objdir, CARGO_SPEC_FILES["test"])
                for tests in self._rust_tests_for_spec
            )
        with self._write_file(mozpath.join(topobjdir, "check-tests.json")) as fh:
            json.dump(
                {"rust": rust_specs, "tests": self._check_tests},
                fh,
                sort_keys=True,
                indent=2,
            )

        with self._write_file(mozpath.join(topobjdir, "macos-bundles.json")) as fh:
            json.dump(
                {"bundles": sorted(self._macos_bundles, key=itemgetter("spec"))},
                fh,
                sort_keys=True,
                indent=2,
            )

    def _add_test_manifest(self, manifests, master_manifests, obj):
        for source in obj.source_relpaths:
            self.backend_input_files.add(mozpath.join(obj.topsrcdir, source))

        add_test_installs(manifests["_test_files"], obj)

        m = master_manifests.setdefault(obj.flavor, (obj.install_prefix, set()))
        m[1].add(obj.manifest_obj_relpath)

        try:
            from reftest import ReftestManifest

            if isinstance(obj.manifest, ReftestManifest):
                # Mark included files as part of the build backend so changes
                # result in re-config.
                self.backend_input_files |= obj.manifest.manifests.keys()
        except ImportError:
            # Ignore errors caused by the reftest module not being present.
            # This can happen when building SpiderMonkey standalone, for example.
            pass

    def _write_master_test_manifests(self, manifests, master_manifests):
        # Make the master test manifest files.
        for flavor, (install_prefix, includes) in master_manifests.items():
            manifest_stem = mozpath.join(install_prefix, f"{flavor}.toml")
            with self._write_file(
                mozpath.join(self.environment.topobjdir, "_tests", manifest_stem)
            ) as master:
                master.write(
                    "# THIS FILE WAS AUTOMATICALLY GENERATED. DO NOT MODIFY BY HAND.\n\n"
                )

                for manifest in sorted(includes):
                    master.write(f'["include:{manifest}"]\n')

            # Catch duplicate inserts.
            try:
                manifests["_tests"].add_optional_exists(manifest_stem)
            except ValueError:
                pass

    def _write_install_manifests(self, dest, manifests):
        man_dir = mozpath.join(self.environment.topobjdir, "_build_manifests", dest)

        for k, manifest in manifests.items():
            with self._write_file(mozpath.join(man_dir, k)) as fh:
                manifest.write(fileobj=fh)

    def _check_test(self, obj, test):
        def path(arg):
            return mozpath.normsep(Path(obj._context, arg).full_path)

        program, *args = test["args"]
        return {
            "argv": [
                path(program),
                *(arg if arg.startswith("-") else path(arg) for arg in args),
            ],
            "cwd": mozpath.normsep(obj.objdir),
            "depends": [path(dep) for dep in test["depends"]],
            "description": test["description"],
            "env": test["env"] or {},
        }

    def _expand_libs(self, input_bin):
        os_libs = []
        shared_libs = []
        static_libs = []
        objs = []

        seen_objs = set()
        seen_libs = set()

        def add_objs(lib):
            for o in lib.objs:
                if o in seen_objs:
                    continue

                seen_objs.add(o)
                objs.append(o)

        def expand(lib, recurse_objs, system_libs):
            if isinstance(lib, (HostLibrary, StaticLibrary, SandboxedWasmLibrary)):
                if lib.no_expand_lib:
                    static_libs.append(lib)
                    recurse_objs = False
                elif recurse_objs:
                    add_objs(lib)

                for l in lib.linked_libraries:
                    expand(l, recurse_objs, system_libs)

                if system_libs:
                    for l in lib.linked_system_libs:
                        if l not in seen_libs:
                            seen_libs.add(l)
                            os_libs.append(l)

            elif isinstance(lib, SharedLibrary):
                if lib not in seen_libs:
                    seen_libs.add(lib)
                    shared_libs.append(lib)

        add_objs(input_bin)

        system_libs = not isinstance(
            input_bin, (HostLibrary, StaticLibrary, SandboxedWasmLibrary)
        )
        for lib in input_bin.linked_libraries:
            if isinstance(lib, (HostLibrary, StaticLibrary, SandboxedWasmLibrary)):
                expand(lib, True, system_libs)
            elif isinstance(lib, SharedLibrary):
                if lib not in seen_libs:
                    seen_libs.add(lib)
                    shared_libs.append(lib)

        for lib in input_bin.linked_system_libs:
            if lib not in seen_libs:
                seen_libs.add(lib)
                os_libs.append(lib)

        # We have to link any Rust libraries after all intermediate static
        # libraries have been listed to ensure that the Rust libraries are
        # searched after the C/C++ objects that might reference Rust symbols.
        rust_libs = [l for l in static_libs if isinstance(l, BaseRustLibrary)]
        static_libs = [l for l in static_libs if not isinstance(l, BaseRustLibrary)]
        # Rust's compiler_builtins defines weak fmod, floor, ceil and other
        # libm functions on all targets but Windows and Apple. Linking libm
        # before the Rust libraries keeps calls from C/C++ code bound to
        # libm's versions. The flag is the only string in the list.
        # Not on Apple targets: there, libm is libSystem, which would then
        # come before the shared libraries, and with the two-level
        # namespace, malloc, free and abort would bind to libSystem instead
        # of libmozglue.
        if (
            rust_libs
            and self.environment.substs.get("OS_ARCH") != "Darwin"
            and isinstance(input_bin, (Program, SimpleProgram, SharedLibrary))
            and input_bin.KIND == "target"
            and "-lm" in os_libs
        ):
            static_libs.append("-lm")
        static_libs += rust_libs

        return (objs, shared_libs, os_libs, static_libs)

    def _make_ar_response_file(self, objdir, objs, name):
        if not objs:
            return None

        if not self.environment.substs.get("AR_SUPPORTS_RESPONSE_FILE"):
            return None

        response_file_path = mozpath.join(objdir, name)
        ref = "@" + response_file_path
        content = "\n".join(objs)

        mkdir(objdir)
        with self._write_file(response_file_path) as fh:
            fh.write(content)

        return ref

    def _make_list_file(self, kind, objdir, objs, name):
        if not objs:
            return None
        if kind == "target":
            list_style = self.environment.substs.get("EXPAND_LIBS_LIST_STYLE")
        else:
            # The host compiler is not necessarily the same kind as the target
            # compiler, so we can't be sure EXPAND_LIBS_LIST_STYLE is the right
            # style to use ; however, all compilers support the `list` type, so
            # use that. That doesn't cause any practical problem because where
            # it really matters to use something else than `list` is when
            # linking tons of objects (because of command line argument limits),
            # which only really happens for libxul.
            list_style = "list"
        list_file_path = mozpath.join(objdir, name)
        objs = [os.path.relpath(o, objdir) for o in objs]
        content = "\n".join(objs)
        if list_style == "filelist":
            ref = "-Wl,-filelist," + list_file_path
        elif list_style == "linkerlist":
            ref = "-Wl,@" + list_file_path
        elif list_style == "list":
            ref = "@" + list_file_path
        else:
            return None

        mkdir(objdir)
        with self._write_file(list_file_path) as fh:
            fh.write(content)

        return ref

    def _handle_generated_sources(self, files):
        self._generated_sources.update(
            mozpath.relpath(f, self.environment.topobjdir) for f in files
        )

    def _handle_xpidl_sources(self):
        bindings_rt_dir = mozpath.join(
            self.environment.topobjdir, "dist", "xpcrs", "rt"
        )
        bindings_bt_dir = mozpath.join(
            self.environment.topobjdir, "dist", "xpcrs", "bt"
        )
        include_dir = mozpath.join(self.environment.topobjdir, "dist", "include")

        self._handle_generated_sources(
            itertools.chain.from_iterable(
                (
                    mozpath.join(include_dir, f"{stem}.h"),
                    mozpath.join(bindings_rt_dir, f"{stem}.rs"),
                    mozpath.join(bindings_bt_dir, f"{stem}.rs"),
                )
                for stem in self._idl_manager.idl_stems()
            )
        )

        self._handle_generated_sources([
            mozpath.join(bindings_rt_dir, "all.rs"),
            mozpath.join(bindings_bt_dir, "all.rs"),
        ])

    def _write_xpidl_list_files(self, manager):
        xpidl_objdir = mozpath.join(self.environment.topobjdir, manager.relobjdir)
        for name, module in manager.modules.items():
            with self._write_file(mozpath.join(xpidl_objdir, f"{name}.idls.txt")) as fh:
                fh.write("".join(f"{f}\n" for f in sorted(module.idl_files)))

    def _write_ipdl_list_file(
        self, ipdl_dir, sorted_nonstatic_ipdl_sources, sorted_static_ipdl_sources
    ):
        # Bug 1885948: Passing all of these filenames directly to ipdl.py as
        # command-line arguments can go over the maximum argument length on
        # Windows (32768 bytes) if the checkout path is sufficiently long.
        ipdl_srcs_path = mozpath.join(ipdl_dir, "ipdlsrcs.txt")
        with self._write_file(ipdl_srcs_path) as srcs:
            for source in sorted_nonstatic_ipdl_sources:
                srcs.write(f"{mozpath.join(ipdl_dir, mozpath.basename(source))}\n")

            for filename in sorted_static_ipdl_sources:
                srcs.write(f"{filename}\n")
        return ipdl_srcs_path

    def _handle_ipdl_collection(self, ipdls):
        ipdl_dir = ipdls.objdir
        sorted_nonstatic_ipdl_sources = sorted(ipdls.all_preprocessed_sources())
        sorted_static_ipdl_sources = sorted(ipdls.all_regular_sources())

        # Preprocessed ipdl files are generated in ipdl_dir.
        ipdl_include_dirs = [ipdl_dir] + sorted(
            set(mozpath.dirname(p) for p in sorted_static_ipdl_sources)
        )

        ipdl_py_dirs = [
            mozpath.normpath(mozpath.join(ipdls.srcdir, d))
            for d in (".", "ipdl", "ipdl/cxx")
        ]
        ipdl_py_deps = sorted(
            mozpath.normsep(p)
            for d in ipdl_py_dirs
            for p in glob.glob(mozpath.join(d, "*.py"))
        )
        self.backend_input_files.update(ipdl_py_dirs)

        self._handle_ipdl_sources(
            ipdl_dir,
            sorted_nonstatic_ipdl_sources,
            sorted_static_ipdl_sources,
            ipdl_include_dirs,
            ipdl_py_deps,
        )

    def _handle_webidl_collection(self, webidls):
        bindings_dir = mozpath.join(self.environment.topobjdir, "dom", "bindings")

        all_inputs = set(webidls.all_static_sources())
        for s in webidls.all_non_static_basenames():
            all_inputs.add(mozpath.join(bindings_dir, s))

        generated_events_stems = webidls.generated_events_stems()
        exported_stems = webidls.all_regular_stems()

        # The WebIDL manager reads configuration from a JSON file. So, we
        # need to write this file early.
        o = dict(
            webidls=sorted(all_inputs),
            generated_events_stems=sorted(generated_events_stems),
            exported_stems=sorted(exported_stems),
            example_interfaces=sorted(webidls.example_interfaces),
        )

        file_lists = mozpath.join(bindings_dir, "file-lists.json")
        with self._write_file(file_lists) as fh:
            json.dump(o, fh, sort_keys=True, indent=2)

        import mozwebidlcodegen

        manager = mozwebidlcodegen.create_build_system_manager(
            self.environment.topsrcdir,
            self.environment.topobjdir,
            mozpath.join(self.environment.topobjdir, "dist"),
        )
        self._handle_generated_sources(manager.expected_build_output_files())
        self._write_unified_files(
            webidls.unified_source_mapping, bindings_dir, poison_windows_h=True
        )
        self._handle_webidl_build(
            bindings_dir,
            webidls.unified_source_mapping,
            webidls,
            manager.expected_build_output_files(),
            manager.GLOBAL_DEFINE_FILES,
            webidls.all_test_cpp_basenames()
            if self.environment.substs.get("ENABLE_TESTS")
            else (),
        )

    def _handle_xpcom_collection(self, manifests):
        components_dir = mozpath.join(manifests.topobjdir, "xpcom", "components")

        # The code generators read their configuration from this file, so it
        # needs to be written early.
        o = dict(manifests=sorted(manifests.all_sources()))

        conf_file = mozpath.join(components_dir, "manifest-lists.json")
        with self._write_file(conf_file) as fh:
            json.dump(o, fh, sort_keys=True, indent=2)

    def _write_unified_file(
        self, unified_file, source_filenames, output_directory, poison_windows_h=False
    ):
        with self._write_file(mozpath.join(output_directory, unified_file)) as f:
            f.write("#define MOZ_UNIFIED_BUILD\n")
            includeTemplate = '#include "%(cppfile)s"'
            if poison_windows_h:
                includeTemplate += (
                    "\n"
                    "#if defined(_WINDOWS_) && !defined(MOZ_WRAPPED_WINDOWS_H)\n"
                    '#pragma message("wrapper failure reason: " MOZ_WINDOWS_WRAPPER_DISABLED_REASON)\n'  # noqa
                    '#error "%(cppfile)s included unwrapped windows.h"\n'
                    "#endif"
                )
            includeTemplate += (
                "\n"
                "#ifdef PL_ARENA_CONST_ALIGN_MASK\n"
                '#error "%(cppfile)s uses PL_ARENA_CONST_ALIGN_MASK, '
                'so it cannot be built in unified mode."\n'
                "#undef PL_ARENA_CONST_ALIGN_MASK\n"
                "#endif\n"
                "#ifdef INITGUID\n"
                '#error "%(cppfile)s defines INITGUID, '
                'so it cannot be built in unified mode."\n'
                "#undef INITGUID\n"
                "#endif"
            )
            for s in source_filenames:
                # Prefer a relative path to make the output not depend on the sourcedir.
                # This makes caching across worktrees possible.
                if os.path.isabs(s):
                    rel_path = mozpath.relpath(s, output_directory)
                else:
                    rel_path = s
                f.write(includeTemplate % {"cppfile": rel_path})
                f.write("\n")

    def _write_unified_files(
        self, unified_source_mapping, output_directory, poison_windows_h=False
    ):
        for unified_file, source_filenames in unified_source_mapping:
            self._write_unified_file(
                unified_file, source_filenames, output_directory, poison_windows_h
            )

    def localized_path(self, relativesrcdir, filename):
        """Return the localized path for a file.

        Given ``relativesrcdir``, a path relative to the topsrcdir, return a path to ``filename``
        from the current locale as specified by ``MOZ_UI_LOCALE``, using ``L10NBASEDIR`` as the
        parent directory for non-en-US locales.
        """
        ab_cd = self.environment.substs["MOZ_UI_LOCALE"]
        # Filenames from LOCALIZED_FILES will start with en-US/.
        if filename.startswith("en-US/"):
            e, filename = filename.split("en-US/")
            assert not e
        if ab_cd == "en-US":
            return mozpath.join(
                self.environment.topsrcdir, relativesrcdir, "en-US", filename
            )
        l10nbase = mozpath.join(self.environment.substs["L10NBASEDIR"], ab_cd)
        if mozpath.basename(relativesrcdir) == "locales":
            l10nrelsrcdir = mozpath.dirname(relativesrcdir)
        else:
            l10nrelsrcdir = relativesrcdir
        return mozpath.join(l10nbase, l10nrelsrcdir, filename)

    def localized_input_path(self, obj, path):
        """Return the path of a locale specific input of a localized generated
        file, for the locale of the build, or None for any other input."""
        if not obj.localized:
            return None
        # Localized generated files can have locale-specific inputs, which
        # are indicated by paths starting with `en-US/` or containing
        # `locales/en-US/`.
        if "locales/en-US" in path:
            # We need an "absolute source path" relative to
            # topsrcdir, like "/source/path".
            if not path.startswith("/"):
                path = "/" + mozpath.relpath(path.full_path, obj.topsrcdir)
            e, f = path.split("locales/en-US/", 1)
            assert f
            return self.localized_path(f"{e.removeprefix('/')}locales", f)
        if path.startswith("en-US/"):
            e, f = path.split("en-US/", 1)
            assert not e
            return self.localized_path(obj.relsrcdir, f)
        return None

    def _write_rust_xpidl_summary(self, manager):
        """Write out a rust file which includes the generated xpcom rust modules"""
        topobjdir = self.environment.topobjdir

        include_tmpl = 'include!(mozbuild::objdir_path!("dist/xpcrs/%s/%s.rs"))'

        # Ensure deterministic output files.
        stems = sorted(manager.idl_stems())

        with self._write_file(
            mozpath.join(topobjdir, "dist", "xpcrs", "rt", "all.rs")
        ) as fh:
            fh.write("// THIS FILE IS GENERATED - DO NOT EDIT\n\n")
            for stem in stems:
                fh.write(include_tmpl % ("rt", stem))
                fh.write(";\n")

        with self._write_file(
            mozpath.join(topobjdir, "dist", "xpcrs", "bt", "all.rs")
        ) as fh:
            fh.write("// THIS FILE IS GENERATED - DO NOT EDIT\n\n")
            fh.write("&[\n")
            for stem in stems:
                fh.write(include_tmpl % ("bt", stem))
                fh.write(",\n")
            fh.write("]\n")
