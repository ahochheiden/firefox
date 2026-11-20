# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

"""Stage, prepare and archive the application package and write its metadata.

Runs the steps in order: the locale manifest, stage,
prepare, sourcestamp, archive, package_name.txt, Windows installer, mozinfo
copy, build information, language pack.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import sys
from pathlib import Path
from typing import Iterable, NamedTuple, Optional, Sequence

import buildconfig
import mozpack.path as mozpath

from mozbuild.action import (
    informulate,
    l10n_merge,
    l10n_stage,
    locale_manifest,
    make_sourcestamp_file,
    nsis_build,
    package_install,
    package_langpack,
    package_prepare,
)
from mozbuild.action import package as package_action
from mozbuild.action.package_stage import package_stage
from mozbuild.packaging import (
    CHROME_STAGE_DIR,
    PackagePaths,
    all_locales,
    multilocale_content,
)
from mozbuild.repackaging.installer import repackage_installer

MODES = ("package", "stage", "install")


def _step(name: str) -> None:
    print(f"package: {name}", flush=True)


def _stage(
    *,
    locale_manifest_path: str,
    base_path: str,
    locales: Iterable[str],
    locale_entries: Sequence[str] = (),
    defines: Iterable[str] = (),
    **package_stage_args,
) -> int:
    locales = all_locales(locales)

    locale_manifest.write_locale_manifest(
        Path(locale_manifest_path), base_path, locales, locale_entries
    )

    return package_stage(
        defines=[f"PKG_LOCALE_MANIFEST={locale_manifest_path}", *defines],
        **package_stage_args,
    )


class _Installer(NamedTuple):
    nsi: str
    setupexe: str
    tag: str
    output: str
    package: Optional[str]
    package_name: Optional[str]


def windows_installer(
    *,
    paths: PackagePaths,
    package: str,
    stub_installer: bool,
    automation: bool,
    config_dir: str = "instgen",
) -> int:
    substs = buildconfig.substs
    topsrcdir = buildconfig.topsrcdir
    app = substs["MOZ_BUILD_APP"]
    installer_srcdir = mozpath.join(topsrcdir, app, "installer", "windows")
    config_path = (
        Path(buildconfig.topobjdir) / app / "installer" / "windows" / config_dir
    )

    makensis = substs["MAKENSISU"]
    makensis_flags = shlex.split(substs.get("MAKENSISU_FLAGS", ""))
    buildid_header = Path(buildconfig.topobjdir) / "buildid.h"
    installers = [
        _Installer(
            nsi="installer.nsi",
            setupexe="setup.exe",
            tag="app.tag",
            output=paths.installer_package,
            package=package,
            package_name=paths.pkg_dir,
        )
    ]
    if stub_installer:
        installers.append(
            _Installer(
                nsi="stub.nsi",
                setupexe="setup-stub.exe",
                tag="stub.tag",
                output=mozpath.join(
                    paths.pkg_output_dir, f"{paths.stub_installer_basename}.exe"
                ),
                package=None,
                package_name=None,
            )
        )
    for installer in installers:
        if rc := nsis_build.nsis_build(
            config_dir=config_path,
            nsi=installer.nsi,
            makensis=makensis,
            makensis_flags=makensis_flags,
            buildid_header=buildid_header,
            output=str(config_path / installer.setupexe),
        ):
            return rc

    # In automation, the installers are created by repackage tasks, from setup.exe
    # and the package, so don't spend time creating them in the build.
    if automation:
        return 0

    os.makedirs(paths.pkg_output_dir, exist_ok=True)
    for installer in installers:
        repackage_installer(
            topsrcdir=topsrcdir,
            tag=mozpath.join(installer_srcdir, installer.tag),
            setupexe=str(config_path / installer.setupexe),
            package=installer.package,
            output=installer.output,
            package_name=installer.package_name,
            sfx_stub=substs["NSIS_SFX_MODULE"],
            use_upx=bool(substs.get("NSIS_USE_UPX")),
        )
    return 0


def _langpack(*, paths: PackagePaths, ab_cd: str) -> int:
    substs = buildconfig.substs
    topsrcdir = buildconfig.topsrcdir
    topobjdir = buildconfig.topobjdir
    l10n_base = substs["L10NBASEDIR"]
    locales_dir = substs["MOZ_PKG_LANGPACK_LOCALES_DIR"]
    merge_dir = mozpath.join(topobjdir, locales_dir, "merge-dir")

    if ab_cd == "en-US":
        metadata_dir = mozpath.join(topsrcdir, locales_dir, "en-US")
    else:
        rc = l10n_merge.main([
            f"--locale={ab_cd}",
            f"--config={mozpath.join(topsrcdir, locales_dir, 'l10n.toml')}",
            f"--l10n-base={l10n_base}",
            f"--target={merge_dir}",
        ])
        if rc:
            return rc
        metadata_dir = mozpath.join(merge_dir, ab_cd, mozpath.dirname(locales_dir))

    xpi_stage = mozpath.join(paths.dist_dir, "xpi-stage", f"locale-{ab_cd}")
    rc = l10n_stage.main([
        f"--locale={ab_cd}",
        f"--manifest={mozpath.join(topobjdir, 'l10n-manifest.json')}",
        f"--merge-tree={mozpath.join(merge_dir, ab_cd)}",
        f"--dest={xpi_stage}",
        f"--topsrcdir={topsrcdir}",
        f"--topobjdir={topobjdir}",
    ])
    if rc:
        return rc

    output = mozpath.join(paths.dist_dir, paths.langpack)
    includes = [
        "chrome",
        "localization",
        *substs.get("MOZ_PKG_LANGPACK_SUBDIRS", []),
    ]
    return package_langpack.main([
        f"--locale={ab_cd}",
        f"--xpi-stage={xpi_stage}",
        f"--metadata={mozpath.join(metadata_dir, 'langpack-metadata.ftl')}",
        f"--output={output}",
        f"--eid=langpack-{ab_cd}@{substs['MOZ_LANGPACK_EID_HOST']}",
        f"--app-version={substs['MOZ_APP_VERSION']}",
        f"--max-app-ver={substs['MOZ_APP_MAXVERSION']}",
        f"--app-name={substs['MOZ_APP_DISPLAYNAME']}",
        f"--l10n-basedir={l10n_base}",
        *[f"--include={include}" for include in includes],
    ])


def package_application(
    *,
    mode: str = "package",
    ab_cd: str = "en-US",
    pkg_dir: Optional[str] = None,
    pkg_path: str = "",
    simple_package_name: Optional[str] = None,
    locales: Sequence[str] = (),
    locale_entries: Sequence[str] = (),
    defines: Sequence[str] = (),
    manifest: Optional[str] = None,
    removals: Optional[str] = None,
    non_resources: Sequence[str] = (),
    no_pkg_files: Sequence[str] = (),
    minify: bool = False,
    minify_js: bool = False,
    minify_pdfjs: bool = False,
    jarlog: Optional[str] = None,
    compress: str = "deflate",
    ignore_errors: bool = False,
    ignore_broken_symlinks: bool = False,
    find_dupes: bool = False,
    warn_dupes: bool = False,
    allowed_dupes: Sequence[str] = (),
    mozharness_zip: bool = False,
    jsshell: bool = False,
    automation: bool = False,
    artifact_build_symbols: Optional[str] = None,
    upload_dir: Optional[str] = None,
    code_coverage: bool = False,
    mozsearch: bool = False,
    moz_fetches_dir: Optional[str] = None,
    rewrite_sanitizer_dylib: bool = False,
    installer: bool = False,
    stub_installer: bool = False,
    langpack: bool = False,
    source_repo_header: Optional[str] = None,
    package_extra_args: Sequence[str] = (),
    destdir: str = "",
    installdir: Optional[str] = None,
    bindir: Optional[str] = None,
) -> int:
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode}, expected one of {', '.join(MODES)}")
    if mode == "install" and (rc := package_install.check_supported()):
        return rc
    substs = buildconfig.substs
    topsrcdir = buildconfig.topsrcdir
    topobjdir = buildconfig.topobjdir
    dist = mozpath.join(topobjdir, "dist")
    app = substs["MOZ_BUILD_APP"]
    paths = PackagePaths(
        substs=substs,
        dist_dir=dist,
        ab_cd=ab_cd,
        pkg_dir=pkg_dir,
        pkg_path=pkg_path,
        simple_name=simple_package_name,
    )
    staged = mozpath.join(dist, paths.pkg_dir)
    binpath = substs["MOZ_PKG_BINPATH"]
    respath = substs["MOZ_PKG_RESPATH"]
    android = app == "mobile/android"
    installer_objdir = mozpath.join(topobjdir, app, "installer")

    destination = staged
    if not manifest and substs.get("MOZ_MACBUNDLE_NAME") and binpath:
        destination = mozpath.join(staged, binpath)

    symbol_archives = []
    if automation and artifact_build_symbols:
        if not upload_dir:
            print(
                "UPLOAD_DIR is not set, so the symbol archives the artifact "
                "build downloaded cannot be found.",
                file=sys.stderr,
            )
            return 1
        symbol_archives.append(
            mozpath.join(upload_dir, f"{paths.symbol_archive_basename}.zip")
        )
        if artifact_build_symbols == "full":
            symbol_archives.append(
                mozpath.join(
                    upload_dir, f"{paths.symbol_full_archive_basename}.tar.zst"
                )
            )
    if rc := package_prepare.check_symbol_archives(symbol_archives):
        return rc

    if mozsearch and not moz_fetches_dir:
        print(
            "MOZ_FETCHES_DIR is not set, so the toolchain the mozsearch SCIP "
            "index is built with cannot be found.",
            file=sys.stderr,
        )
        return 1

    prefix = (binpath if android else respath) if manifest else "bin"
    extra_sources = []
    for locale in locales:
        if locale == "en-US":
            continue
        chrome_stage = mozpath.join(dist, CHROME_STAGE_DIR, f"locale-{locale}")
        if not os.path.isdir(mozpath.join(chrome_stage, prefix)):
            print(
                f"No chrome files are staged for locale {locale} in "
                f"{chrome_stage}. Run `./mach build chrome-{locale}` first.",
                file=sys.stderr,
            )
            return 1
        extra_sources.append(chrome_stage)
    contents = None
    if extra_sources:
        contents = {
            mozpath.join(prefix, "res", "multilocale.txt"): multilocale_content(
                locales
            ).encode()
        }

    _step("stage")
    rc = _stage(
        locale_manifest_path=mozpath.join(installer_objdir, "locale-manifest.in"),
        base_path="@BINPATH@" if android else "@RESPATH@",
        locales=locales,
        locale_entries=locale_entries,
        source=dist,
        extra_sources=extra_sources,
        contents=contents,
        destination=destination,
        manifest=manifest,
        removals=removals,
        defines=defines,
        no_pkg_files=no_pkg_files,
        package_format=substs["MOZ_PACKAGER_FORMAT"],
        non_resources=non_resources,
        jarlog=jarlog,
        compress=compress,
        minify=minify,
        minify_js=minify_js,
        minify_pdfjs=minify_pdfjs,
        ignore_errors=ignore_errors,
        ignore_broken_symlinks=ignore_broken_symlinks,
    )
    if rc or mode == "stage":
        return rc

    archives = []
    xpt_dir = None
    if substs.get("MOZ_ARTIFACT_BUILDS"):
        xpt_dir = mozpath.join(dist, "xpt_artifacts")
    elif substs.get("COMPILE_ENVIRONMENT"):
        xpt_dir = mozpath.join(topobjdir, "config", "makefiles", "xpidl")
    if xpt_dir:
        archives.append([
            xpt_dir,
            mozpath.join(
                paths.pkg_output_dir, f"{paths.xpt_artifacts_archive_basename}.zip"
            ),
            "*.xpt",
        ])
    cocoa = substs.get("MOZ_WIDGET_TOOLKIT") == "cocoa"
    if (
        paths.update_framework_artifacts_archive_basename
        and cocoa
        and (substs.get("MOZ_ARTIFACT_BUILDS") or substs.get("COMPILE_ENVIRONMENT"))
    ):
        archives.append([
            mozpath.join(dist, "update_framework_artifacts"),
            mozpath.join(
                paths.pkg_output_dir,
                f"{paths.update_framework_artifacts_archive_basename}.zip",
            ),
            "*.framework",
        ])

    libmegazord = None
    if substs.get("MOZ_APPSERVICES_IN_TREE") and substs.get(
        "MOZ_LIBMEGAZORD_ARTIFACTS"
    ):
        libmegazord = [
            mozpath.join(dist, "bin"),
            mozpath.join(
                paths.pkg_output_dir,
                f"{paths.libmegazord_artifacts_archive_basename}.zip",
            ),
        ]

    _step("prepare")
    rc = package_prepare.package_prepare(
        staged_dir=staged,
        topsrcdir=topsrcdir,
        topobjdir=topobjdir,
        moz_fetches_dir=moz_fetches_dir,
        check_dupes=find_dupes,
        defines=defines,
        warn_dupes=warn_dupes,
        allowed_dupes=allowed_dupes,
        mozharness_zip=(
            mozpath.join(paths.pkg_output_dir, paths.mozharness_package)
            if mozharness_zip
            else None
        ),
        jsshell=(
            [
                mozpath.join(dist, "bin"),
                paths.jsshell,
                mozpath.join(topobjdir, "jsshell-archive.list"),
            ]
            if jsshell
            else None
        ),
        chrome_map=code_coverage or mozsearch,
        code_coverage_archive=(
            mozpath.join(
                paths.pkg_output_dir, f"{paths.code_coverage_archive_basename}.zip"
            )
            if code_coverage
            else None
        ),
        mozsearch_index=(
            mozpath.join(
                paths.pkg_output_dir, f"{paths.mozsearch_archive_basename}.zip"
            )
            if mozsearch
            else None
        ),
        mozsearch_includemap=(
            mozpath.join(
                paths.pkg_output_dir, f"{paths.mozsearch_includemap_basename}.map"
            )
            if mozsearch
            else None
        ),
        mozsearch_scip_index=(
            mozpath.join(
                paths.pkg_output_dir, f"{paths.mozsearch_scip_index_basename}.zip"
            )
            if mozsearch
            else None
        ),
        mozsearch_java_index=(
            mozpath.join(
                paths.pkg_output_dir, f"{paths.mozsearch_java_index_basename}.zip"
            )
            if mozsearch and android
            else None
        ),
        rewrite_sanitizer_dylib=(
            mozpath.join(staged, binpath) if rewrite_sanitizer_dylib else None
        ),
        archives=archives,
        libmegazord_artifacts=libmegazord,
    )
    if rc:
        return rc

    if mode == "install":
        return package_install.package_install(
            destdir=destdir,
            installdir=installdir,
            bindir=bindir,
            pkg_dir=pkg_dir,
        )

    sourcestamp_argv = [
        "--output",
        paths.sourcestamp_file,
        "--buildid-header",
        mozpath.join(topobjdir, "buildid.h"),
    ]
    if source_repo_header:
        sourcestamp_argv += ["--source-repo-header", source_repo_header]
    _step("sourcestamp")
    if rc := make_sourcestamp_file.main(sourcestamp_argv):
        return rc

    pkg_format = substs["MOZ_PKG_FORMAT"]
    if pkg_format != "APK":
        _step("archive")
        if rc := package_action.main([
            "--format",
            pkg_format,
            "--cwd",
            dist,
            "--pkg-dir",
            paths.pkg_dir,
            "--output-dir",
            pkg_path,
            "--basename",
            paths.basename,
            "--tar",
            substs["TAR"],
            *package_extra_args,
        ]):
            return rc

    with open(
        mozpath.join(dist, "package_name.txt"), "w", encoding="utf-8", newline=""
    ) as out:
        out.write(f"{paths.package}\n")

    if installer and substs.get("OS_ARCH") == "WINNT" and pkg_format == "ZIP":
        _step("installer")
        if rc := windows_installer(
            paths=paths,
            package=mozpath.join(dist, paths.package),
            stub_installer=stub_installer,
            automation=automation,
        ):
            return rc

    if automation:
        _step("build information")
        shutil.copyfile(mozpath.join(topobjdir, "mozinfo.json"), paths.mozinfo_file)

        informulate_argv = [
            paths.buildinfo_file,
            paths.buildhub_json,
            paths.buildid_info_txt_file,
            f"--ab-cd={ab_cd}",
        ]
        if android and not substs.get("MOZ_ANDROID_WITH_FENNEC"):
            informulate_argv.append("--no-download")
        else:
            informulate_argv += [
                f"--package={mozpath.join(dist, paths.package)}",
                f"--installer={paths.installer_package or ''}",
            ]
        if rc := informulate.main(informulate_argv):
            return rc

    if langpack:
        _step("langpack")
        return _langpack(paths=paths, ab_cd=ab_cd)

    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Stage, prepare and archive the application package and "
        "write its metadata. Arguments after `--` are passed to the archive step.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--mode",
        default="package",
        choices=MODES,
        help="How far to take the package. `stage` stops after the staged tree, "
        "`install` installs it under a prefix, and `package` writes the archive "
        "and its metadata.",
    )
    parser.add_argument("--ab-cd", default="en-US", help="The locale being packaged")
    parser.add_argument("--pkg-dir", help="Staged package directory name")
    parser.add_argument("--pkg-path", default="", help="Prefix inside the dist folder")
    parser.add_argument(
        "--simple-package-name",
        metavar="NAME",
        help="Package basename to use in place of the configured one",
    )
    parser.add_argument(
        "--locale",
        action="append",
        default=[],
        dest="locales",
        metavar="AB_CD",
        help="Locale to list in the chrome multilocale inputs. Repeatable.",
    )
    parser.add_argument(
        "--locale-entry",
        action="append",
        default=[],
        dest="locale_entries",
        metavar="PREFIX",
        help="Chrome locale entry prefix. Repeatable.",
    )
    parser.add_argument(
        "-D",
        dest="defines",
        action="append",
        default=[],
        metavar="VAR[=VAL]",
        help="Define a variable. Repeatable, and later definitions win.",
    )
    parser.add_argument("--manifest", help="Package manifest file")
    parser.add_argument("--removals", help="removed-files source file")
    parser.add_argument(
        "--non-resource",
        action="append",
        default=[],
        dest="non_resources",
        metavar="PATTERN",
        help="Extra files not to be considered as resources. Repeatable.",
    )
    parser.add_argument(
        "--no-pkg-files",
        action="append",
        default=[],
        metavar="PATTERN",
        help="Pattern of files never to package. Repeatable.",
    )
    parser.add_argument("--minify", action="store_true", help="Compact staged files")
    parser.add_argument(
        "--minify-js", action="store_true", help="Minify JavaScript files"
    )
    parser.add_argument(
        "--minify-pdfjs", action="store_true", help="Minify PDF.js JavaScript files"
    )
    parser.add_argument("--jarlog", help="File containing jar access logs")
    parser.add_argument(
        "--compress",
        choices=("none", "deflate"),
        default="deflate",
        help="Use given jar compression (default: %(default)s)",
    )
    parser.add_argument(
        "--ignore-errors", action="store_true", help="Transform errors into warnings"
    )
    parser.add_argument(
        "--ignore-broken-symlinks",
        action="store_true",
        help="Do not fail when processing broken symlinks",
    )
    parser.add_argument(
        "--find-dupes",
        action="store_true",
        help="Check the staged tree for duplicated files",
    )
    parser.add_argument(
        "--warn-dupes",
        action="store_true",
        help="Warn about unexpected duplicated files instead of failing",
    )
    parser.add_argument(
        "--allowed-dupes",
        action="append",
        default=[],
        metavar="PATH",
        help="File listing duplicates that are allowed. Repeatable.",
    )
    parser.add_argument(
        "--mozharness-zip", action="store_true", help="Archive mozharness"
    )
    parser.add_argument(
        "--jsshell", action="store_true", help="Archive the JavaScript shell"
    )
    parser.add_argument(
        "--automation",
        action="store_true",
        help="Also write the artifacts automation uploads",
    )
    parser.add_argument(
        "--artifact-build-symbols",
        metavar="KIND",
        help="Require the symbol archives an artifact build downloaded",
    )
    parser.add_argument(
        "--upload-dir", metavar="DIR", help="Directory holding downloaded artifacts"
    )
    parser.add_argument(
        "--code-coverage", action="store_true", help="Archive code coverage data"
    )
    parser.add_argument(
        "--mozsearch", action="store_true", help="Archive the mozsearch indexes"
    )
    parser.add_argument(
        "--moz-fetches-dir", metavar="DIR", help="Directory holding fetched toolchains"
    )
    parser.add_argument(
        "--rewrite-sanitizer-dylib",
        action="store_true",
        help="Rewrite sanitizer runtime dylib paths in the staged tree",
    )
    parser.add_argument(
        "--installer", action="store_true", help="Also build the Windows installer"
    )
    parser.add_argument(
        "--stub-installer", action="store_true", help="Also build the stub installer"
    )
    parser.add_argument(
        "--langpack", action="store_true", help="Also build the language pack"
    )
    parser.add_argument(
        "--source-repo-header", metavar="PATH", help="Generated source-repo.h"
    )
    parser.add_argument(
        "--destdir",
        default="",
        metavar="DIR",
        help="Prefix every installed path with this staging directory",
    )
    parser.add_argument(
        "--installdir", metavar="DIR", help="Directory the application is installed in"
    )
    parser.add_argument(
        "--bindir", metavar="DIR", help="Directory the launcher symlink is created in"
    )
    return parser


def main(argv: list[str]) -> int:
    package_extra_args = []
    if "--" in argv:
        split = argv.index("--")
        argv, package_extra_args = argv[:split], argv[split + 1 :]
    args = _parser().parse_args(argv)
    return package_application(package_extra_args=package_extra_args, **vars(args))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
