# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import functools
import os
import pickle
import re
import unittest
from types import SimpleNamespace

import mozpack.path as mozpath
from mozfile import json
from mozpack.copier import FileRegistry
from mozpack.manifests import InstallManifest
from mozunit import main

from mozbuild.backend import get_backend_class
from mozbuild.backend.common import (
    COMPILE_DESCRIPTIONS,
    LINK_DESCRIPTIONS,
    file_installs,
    install_manifest_base,
    locale_repack_description,
)
from mozbuild.backend.recursivemake import RecursiveMakeBackend, RecursiveMakeTraversal
from mozbuild.backend.test_manifest import TestManifestBackend
from mozbuild.frontend.data import FinalTargetFiles
from mozbuild.frontend.emitter import TreeMetadataEmitter
from mozbuild.frontend.reader import BuildReader
from mozbuild.test.backend.common import BackendTester


class TestRecursiveMakeTraversal(unittest.TestCase):
    def test_traversal(self):
        traversal = RecursiveMakeTraversal()
        traversal.add("", dirs=["A", "B", "C"])
        traversal.add("", dirs=["D"])
        traversal.add("A")
        traversal.add("B", dirs=["E", "F"])
        traversal.add("C", dirs=["G", "H"])
        traversal.add("D", dirs=["I", "K"])
        traversal.add("D", dirs=["J", "L"])
        traversal.add("E")
        traversal.add("F")
        traversal.add("G")
        traversal.add("H")
        traversal.add("I", dirs=["M", "N"])
        traversal.add("J", dirs=["O", "P"])
        traversal.add("K", dirs=["Q", "R"])
        traversal.add("L", dirs=["S"])
        traversal.add("M")
        traversal.add("N", dirs=["T"])
        traversal.add("O")
        traversal.add("P", dirs=["U"])
        traversal.add("Q")
        traversal.add("R", dirs=["V"])
        traversal.add("S", dirs=["W"])
        traversal.add("T")
        traversal.add("U")
        traversal.add("V")
        traversal.add("W", dirs=["X"])
        traversal.add("X")

        parallels = set(("G", "H", "I", "J", "O", "P", "Q", "R", "U"))

        def filter(current, subdirs):
            return (
                current,
                [d for d in subdirs.dirs if d in parallels],
                [d for d in subdirs.dirs if d not in parallels],
            )

        start, deps = traversal.compute_dependencies(filter)
        self.assertEqual(start, ("X",))
        self.maxDiff = None
        self.assertEqual(
            deps,
            {
                "A": ("",),
                "B": ("A",),
                "C": ("F",),
                "D": ("G", "H"),
                "E": ("B",),
                "F": ("E",),
                "G": ("C",),
                "H": ("C",),
                "I": ("D",),
                "J": ("D",),
                "K": ("T", "O", "U"),
                "L": ("Q", "V"),
                "M": ("I",),
                "N": ("M",),
                "O": ("J",),
                "P": ("J",),
                "Q": ("K",),
                "R": ("K",),
                "S": ("L",),
                "T": ("N",),
                "U": ("P",),
                "V": ("R",),
                "W": ("S",),
                "X": ("W",),
            },
        )

        self.assertEqual(
            list(traversal.traverse("", filter)),
            [
                "",
                "A",
                "B",
                "E",
                "F",
                "C",
                "G",
                "H",
                "D",
                "I",
                "M",
                "N",
                "T",
                "J",
                "O",
                "P",
                "U",
                "K",
                "Q",
                "R",
                "V",
                "L",
                "S",
                "W",
                "X",
            ],
        )

        self.assertEqual(list(traversal.traverse("C", filter)), ["C", "G", "H"])

    def test_traversal_2(self):
        traversal = RecursiveMakeTraversal()
        traversal.add("", dirs=["A", "B", "C"])
        traversal.add("A")
        traversal.add("B", dirs=["D", "E", "F"])
        traversal.add("C", dirs=["G", "H", "I"])
        traversal.add("D")
        traversal.add("E")
        traversal.add("F")
        traversal.add("G")
        traversal.add("H")
        traversal.add("I")

        start, deps = traversal.compute_dependencies()
        self.assertEqual(start, ("I",))
        self.assertEqual(
            deps,
            {
                "A": ("",),
                "B": ("A",),
                "C": ("F",),
                "D": ("B",),
                "E": ("D",),
                "F": ("E",),
                "G": ("C",),
                "H": ("G",),
                "I": ("H",),
            },
        )

    def test_traversal_filter(self):
        traversal = RecursiveMakeTraversal()
        traversal.add("", dirs=["A", "B", "C"])
        traversal.add("A")
        traversal.add("B", dirs=["D", "E", "F"])
        traversal.add("C", dirs=["G", "H", "I"])
        traversal.add("D")
        traversal.add("E")
        traversal.add("F")
        traversal.add("G")
        traversal.add("H")
        traversal.add("I")

        def filter(current, subdirs):
            if current == "B":
                current = None
            return current, [], subdirs.dirs

        start, deps = traversal.compute_dependencies(filter)
        self.assertEqual(start, ("I",))
        self.assertEqual(
            deps,
            {
                "A": ("",),
                "C": ("F",),
                "D": ("A",),
                "E": ("D",),
                "F": ("E",),
                "G": ("C",),
                "H": ("G",),
                "I": ("H",),
            },
        )

    def test_traversal_parallel(self):
        traversal = RecursiveMakeTraversal()
        traversal.add("", dirs=["A", "B", "C"])
        traversal.add("A")
        traversal.add("B", dirs=["D", "E", "F"])
        traversal.add("C", dirs=["G", "H", "I"])
        traversal.add("D")
        traversal.add("E")
        traversal.add("F")
        traversal.add("G")
        traversal.add("H")
        traversal.add("I")
        traversal.add("J")

        def filter(current, subdirs):
            return current, subdirs.dirs, []

        start, deps = traversal.compute_dependencies(filter)
        self.assertEqual(start, ("A", "D", "E", "F", "G", "H", "I", "J"))
        self.assertEqual(
            deps,
            {
                "A": ("",),
                "B": ("",),
                "C": ("",),
                "D": ("B",),
                "E": ("B",),
                "F": ("B",),
                "G": ("C",),
                "H": ("C",),
                "I": ("C",),
                "J": ("",),
            },
        )


class TestRecursiveMakeBackend(BackendTester):
    def test_basic(self):
        """Ensure the RecursiveMakeBackend works without error."""
        env = self._consume("stub0", RecursiveMakeBackend)
        self.assertTrue(
            os.path.exists(mozpath.join(env.topobjdir, "backend.RecursiveMakeBackend"))
        )
        self.assertTrue(
            os.path.exists(
                mozpath.join(env.topobjdir, "backend.RecursiveMakeBackend.in")
            )
        )

    def test_output_files(self):
        """Ensure proper files are generated."""
        env = self._consume("stub0", RecursiveMakeBackend)

        expected = ["", "dir1", "dir2"]

        for d in expected:
            out_makefile = mozpath.join(env.topobjdir, d, "Makefile")
            out_backend = mozpath.join(env.topobjdir, d, "backend.mk")

            self.assertTrue(os.path.exists(out_makefile))
            self.assertTrue(os.path.exists(out_backend))

    def test_makefile_conversion(self):
        """Ensure Makefile.in is converted properly."""
        env = self._consume("stub0", RecursiveMakeBackend)

        p = mozpath.join(env.topobjdir, "Makefile")

        lines = [l.strip() for l in open(p).readlines()[1:] if not l.startswith("#")]
        self.assertEqual(
            lines,
            [
                "DEPTH := .",
                "topobjdir := %s" % env.topobjdir,
                "topsrcdir := %s" % env.topsrcdir,
                "srcdir := %s" % env.topsrcdir,
                "srcdir_rel := %s" % mozpath.relpath(env.topsrcdir, env.topobjdir),
                "relativesrcdir := .",
                "include $(DEPTH)/config/autoconf.mk",
                "",
                "FOO := foo",
                "",
                "include $(topsrcdir)/config/recurse.mk",
            ],
        )

    def test_missing_makefile_in(self):
        """Ensure missing Makefile.in results in Makefile creation."""
        env = self._consume("stub0", RecursiveMakeBackend)

        p = mozpath.join(env.topobjdir, "dir2", "Makefile")
        self.assertTrue(os.path.exists(p))

        lines = [l.strip() for l in open(p).readlines()]
        self.assertEqual(len(lines), 10)

        self.assertTrue(lines[0].startswith("# THIS FILE WAS AUTOMATICALLY"))

    def test_backend_mk(self):
        """Ensure backend.mk file is written out properly."""
        env = self._consume("stub0", RecursiveMakeBackend)

        p = mozpath.join(env.topobjdir, "backend.mk")

        lines = [l.strip() for l in open(p).readlines()[2:]]
        self.assertEqual(lines, ["DIRS := dir1 dir2"])

        # Make env.substs writable to add ENABLE_TESTS
        env.substs = dict(env.substs)
        env.substs["ENABLE_TESTS"] = "1"
        self._consume("stub0", RecursiveMakeBackend, env=env)
        p = mozpath.join(env.topobjdir, "backend.mk")

        lines = [l.strip() for l in open(p).readlines()[2:]]
        self.assertEqual(lines, ["DIRS := dir1 dir2 dir3"])

    def test_mtime_no_change(self):
        """Ensure mtime is not updated if file content does not change."""

        env = self._consume("stub0", RecursiveMakeBackend)

        makefile_path = mozpath.join(env.topobjdir, "Makefile")
        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        makefile_mtime = os.path.getmtime(makefile_path)
        backend_mtime = os.path.getmtime(backend_path)

        reader = BuildReader(env)
        emitter = TreeMetadataEmitter(env)
        backend = RecursiveMakeBackend(env)
        backend.consume(emitter.emit(reader.read_topsrcdir()))

        self.assertEqual(os.path.getmtime(makefile_path), makefile_mtime)
        self.assertEqual(os.path.getmtime(backend_path), backend_mtime)

    def test_substitute_config_files(self):
        """Ensure substituted config files are produced."""
        env = self._consume("substitute_config_files", RecursiveMakeBackend)

        p = mozpath.join(env.topobjdir, "foo")
        self.assertTrue(os.path.exists(p))
        lines = [l.strip() for l in open(p).readlines()]
        self.assertEqual(lines, ["TEST = foo"])

    def test_install_substitute_config_files(self):
        """Ensure we recurse into the dirs that install substituted config files."""
        env = self._consume("install_substitute_config_files", RecursiveMakeBackend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        lines = [l.strip() for l in open(root_deps_path).readlines()]

        # Make sure we actually recurse into the sub directory during export to
        # install the subst file.
        self.assertTrue(any(l == "recurse_export: sub/export" for l in lines))

    def _locale_repack_lines(self, env):
        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            lines = fh.read().splitlines()
        start = lines.index("locales/de.l10n-listing:")
        end = next(i for i, l in enumerate(lines) if l.startswith("EXTRA_MDDEPEND"))
        return lines[start : end + 1]

    def test_mozjs_install(self):
        def root_backend_mk(env):
            with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
                return fh.read()

        env = self._consume("exports", RecursiveMakeBackend)
        self.assertNotIn("mozjs_install", root_backend_mk(env))

        env = self._get_environment("exports", substs={"JS_STANDALONE": "1"})
        env = self._consume("exports", RecursiveMakeBackend, env=env)
        self.assertIn(
            "install:\n\t$(call py_action,mozjs_install)\n",
            root_backend_mk(env),
        )
        self.assertNotIn("mozjs-install", root_backend_mk(env))

    def test_locale_repacks(self):
        env = self._get_environment(
            "locale-repacks", substs={"MOZ_PKG_LANGPACK_SUBDIRS": ["browser"]}
        )
        env = self._consume("locale-repacks", RecursiveMakeBackend, env=env)
        self.assertEqual(
            self._locale_repack_lines(env),
            [
                "locales/de.l10n-listing:",
                "\t$(call py_action,l10n_listing de,--locale=de "
                "--config=$(topsrcdir)/locales/l10n.toml --l10n-base=$(L10NBASEDIR) "
                "--output=locales/de.l10n-listing.txt "
                "--dep-file=locales/$(MDDEPDIR)/de.merge.stamp.pp "
                "--dep-target=locales/de.merge.stamp)",
                "locales/de.l10n-listing.txt: locales/de.l10n-listing ;",
                "locales/de.merge.stamp: locales/de.l10n-listing.txt",
                "\t$(call py_action,l10n_merge de,--locale=de "
                "--config=$(topsrcdir)/locales/l10n.toml --l10n-base=$(L10NBASEDIR) "
                "--target=$(topobjdir)/locales/merge-dir)",
                "\t@$(TOUCH) $@",
                "locales/de.stage.stamp: locales/de.merge.stamp "
                "$(DEPTH)/l10n-manifest.json",
                "\t$(call py_action,l10n_stage de,--locale=de "
                "--manifest=$(DEPTH)/l10n-manifest.json "
                "--merge-tree=$(topobjdir)/locales/merge-dir/de "
                "--dest=$(DIST)/xpi-stage/locale-de "
                "--topsrcdir=$(topsrcdir) --topobjdir=$(DEPTH) "
                "--dep-file=locales/$(MDDEPDIR)/de.stage.stamp.pp "
                "--dep-target=locales/de.stage.stamp)",
                "\t@$(TOUCH) $@",
                "merge-de: locales/de.merge.stamp",
                "l10n-de: locales/de.stage.stamp",
                "$(DIST)/chrome-stage/locale-de/stamp: locales/de.merge.stamp "
                "$(DEPTH)/l10n-manifest.json",
                "\t$(call py_action,l10n_stage de,--locale=de "
                "--manifest=$(DEPTH)/l10n-manifest.json "
                "--merge-tree=$(topobjdir)/locales/merge-dir/de "
                "--dest='$(DIST)/chrome-stage/locale-de/bin' "
                "--topsrcdir=$(topsrcdir) --topobjdir=$(DEPTH) --mode=chrome "
                "--dep-file=locales/$(MDDEPDIR)/de.chrome.stamp.pp "
                "--dep-target=$(DIST)/chrome-stage/locale-de/stamp)",
                "\t@$(TOUCH) $@",
                "chrome-de: $(DIST)/chrome-stage/locale-de/stamp",
                "langpack-de: locales/de.stage.stamp",
                "\t$(call py_action,package_langpack de,--locale=de "
                "--xpi-stage=$(DIST)/xpi-stage/locale-de "
                "--metadata=$(topobjdir)/locales/merge-dir/de/locales/"
                "langpack-metadata.ftl "
                "--app-version=$(MOZ_APP_VERSION) "
                "--max-app-ver=$(MOZ_APP_MAXVERSION) "
                "--app-name='$(MOZ_APP_DISPLAYNAME)' --l10n-basedir='$(L10NBASEDIR)' "
                "--include=chrome --include=localization --include=browser)",
                "repackage-zip-de: locales/de.stage.stamp",
                "\t$(call py_action,l10n_repackage de,--locale=de "
                "--mach=$(topsrcdir)/mach --l10n-stage='$(ABS_DIST)/l10n-stage/de' "
                "--xpi-stage='$(ABS_DIST)/xpi-stage/locale-de' "
                "--pkg-format=$(MOZ_PKG_FORMAT) --tar=$(TAR) "
                "--moz-widget-toolkit=$(MOZ_WIDGET_TOOLKIT) --os-arch=$(OS_ARCH) "
                "--installer-dir='$(DEPTH)/$(MOZ_BUILD_APP)/installer/windows' "
                "--real-locale-mergedir='$(topobjdir)/locales/merge-dir/de' "
                "$(if $(MOZ_PACKAGER_MINIFY),--minify) $(MOZ_PACKAGE_EXTRA_ARGS))",
                "installers-de: langpack-de repackage-zip-de",
                ".PHONY: locales/de.l10n-listing merge-de l10n-de chrome-de "
                "langpack-de repackage-zip-de installers-de",
                "EXTRA_MDDEPEND_FILES += locales/$(MDDEPDIR)/de.merge.stamp.pp "
                "locales/$(MDDEPDIR)/de.stage.stamp.pp "
                "locales/$(MDDEPDIR)/de.chrome.stamp.pp",
            ],
        )

    def test_locale_repacks_chrome_package_manifest(self):
        env = self._get_environment(
            "locale-repacks",
            substs={
                "MOZ_PKG_MANIFEST": "/src/browser/installer/package-manifest.in",
                "MOZ_PKG_RESPATH": "Firefox Nightly.app/Contents/Resources",
            },
        )
        env = self._consume("locale-repacks", RecursiveMakeBackend, env=env)
        lines = self._locale_repack_lines(env)
        self.assertEqual(
            [l for l in lines if "--mode=chrome" in l],
            [
                "\t$(call py_action,l10n_stage de,--locale=de "
                "--manifest=$(DEPTH)/l10n-manifest.json "
                "--merge-tree=$(topobjdir)/locales/merge-dir/de "
                "--dest='$(DIST)/chrome-stage/locale-de/"
                "Firefox Nightly.app/Contents/Resources' "
                "--topsrcdir=$(topsrcdir) --topobjdir=$(DEPTH) --mode=chrome "
                "--dep-file=locales/$(MDDEPDIR)/de.chrome.stamp.pp "
                "--dep-target=$(DIST)/chrome-stage/locale-de/stamp)",
            ],
        )

    def test_locale_repacks_android(self):
        env = self._get_environment(
            "locale-repacks", substs={"MOZ_WIDGET_TOOLKIT": "android"}
        )
        env = self._consume("locale-repacks", RecursiveMakeBackend, env=env)
        lines = self._locale_repack_lines(env)

        self.assertEqual(
            [l for l in lines if not l.startswith("\t")],
            [
                "locales/de.l10n-listing:",
                "locales/de.l10n-listing.txt: locales/de.l10n-listing ;",
                "locales/de.merge.stamp: locales/de.l10n-listing.txt",
                "locales/de.stage.stamp: locales/de.merge.stamp "
                "$(DEPTH)/l10n-manifest.json",
                "merge-de: locales/de.merge.stamp",
                "l10n-de: locales/de.stage.stamp",
                "$(DIST)/chrome-stage/locale-de/stamp: locales/de.merge.stamp "
                "$(DEPTH)/l10n-manifest.json",
                "chrome-de: $(DIST)/chrome-stage/locale-de/stamp",
                ".PHONY: locales/de.l10n-listing merge-de l10n-de chrome-de",
                "EXTRA_MDDEPEND_FILES += locales/$(MDDEPDIR)/de.merge.stamp.pp "
                "locales/$(MDDEPDIR)/de.stage.stamp.pp "
                "locales/$(MDDEPDIR)/de.chrome.stamp.pp",
            ],
        )

    def test_locale_repacks_langpack_metadata(self):
        obj = SimpleNamespace(
            locale="de",
            relobjdir="browser/locales",
            relsrcdir="browser/locales",
            topsrcdir="/src",
            config=SimpleNamespace(substs={}),
            l10n_toml=SimpleNamespace(full_path="/src/browser/locales/l10n.toml"),
        )
        self.assertEqual(
            locale_repack_description(obj).langpack_metadata,
            "browser/locales/merge-dir/de/browser/langpack-metadata.ftl",
        )

    def test_locale_repacks_directory(self):
        env = self._consume("locale-repacks", RecursiveMakeBackend)
        with open(mozpath.join(env.topobjdir, "locales", "backend.mk")) as fh:
            lines = fh.read().splitlines()[2:]

        self.assertEqual(
            lines,
            [
                "merge-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
                "l10n-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
                "chrome-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
                "langpack-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
                "repackage-zip-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
                "package-win32-installer-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
                "installers-%:",
                "\t$(MAKE) -C $(DEPTH) $@",
            ],
        )

    def test_locale_repacks_windows(self):
        env = self._get_environment(
            "locale-repacks",
            substs={
                "OS_ARCH": "WINNT",
                "MAKENSISU": "makensis",
                "MOZ_BUILD_APP": "browser",
            },
        )
        env = self._consume("locale-repacks", RecursiveMakeBackend, env=env)
        lines = self._locale_repack_lines(env)

        self.assertEqual(
            [l for l in lines if "installer" in l],
            [
                "repackage-zip-de: locales/de.stage.stamp "
                "browser/installer/windows/nsis-stage.stamp",
                "\t$(call py_action,l10n_repackage de,--locale=de "
                "--mach=$(topsrcdir)/mach --l10n-stage='$(ABS_DIST)/l10n-stage/de' "
                "--xpi-stage='$(ABS_DIST)/xpi-stage/locale-de' "
                "--pkg-format=$(MOZ_PKG_FORMAT) --tar=$(TAR) "
                "--moz-widget-toolkit=$(MOZ_WIDGET_TOOLKIT) --os-arch=$(OS_ARCH) "
                "--installer-dir='$(DEPTH)/$(MOZ_BUILD_APP)/installer/windows' "
                "--real-locale-mergedir='$(topobjdir)/locales/merge-dir/de' "
                "$(if $(MOZ_PACKAGER_MINIFY),--minify) $(MOZ_PACKAGE_EXTRA_ARGS))",
                "package-win32-installer-de: repackage-zip-de",
                "\t$(call py_action,l10n_installer de,--locale=de)",
                "installers-de: langpack-de repackage-zip-de package-win32-installer-de",
                ".PHONY: locales/de.l10n-listing merge-de l10n-de chrome-de "
                "langpack-de repackage-zip-de package-win32-installer-de installers-de",
            ],
        )

    def test_variable_passthru(self):
        """Ensure variable passthru is written out correctly."""
        env = self._consume("variable_passthru", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = {
            "COMPILE_SYNTAX_ONLY": ["COMPILE_SYNTAX_ONLY := 1"],
            "WIN32_EXE_LDFLAGS": ["WIN32_EXE_LDFLAGS += -subsystem:console"],
        }

        for var, val in expected.items():
            # print("test_variable_passthru[%s]" % (var))
            found = [str for str in lines if str.startswith(var)]
            self.assertEqual(found, val)

    def test_compile_flags(self):
        env = self._consume("sources", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "config", "compile-flags.mk")) as fh:
            lines = fh.read().splitlines()
        target = "$(COMPUTED_PGO_CFLAGS) $(_DEPEND_CFLAGS) $(MOZ_COLOR_CFLAGS)"
        self.assertEqual(
            lines,
            [
                "HOST_CFLAGS = $(COMPUTED_HOST_CFLAGS) $(_HOST_DEPEND_CFLAGS)",
                "HOST_CXXFLAGS = $(COMPUTED_HOST_CXXFLAGS) $(_HOST_DEPEND_CFLAGS)",
                "SFLAGS = $(COMPUTED_SFLAGS)",
                f"COMPILE_CFLAGS = $(COMPUTED_CFLAGS) {target}",
                f"COMPILE_CXXFLAGS = $(COMPUTED_CXXFLAGS) {target}",
                f"COMPILE_CMFLAGS = $(COMPUTED_CFLAGS) $(COMPUTED_CMFLAGS) {target}",
                "COMPILE_CMMFLAGS = $(COMPUTED_CXXFLAGS) $(COMPUTED_CMMFLAGS)"
                f" {target}",
                "ASFLAGS = $(COMPUTED_ASFLAGS)",
                "WASM_CFLAGS = $(COMPUTED_WASM_CFLAGS) $(_DEPEND_CFLAGS)"
                " $(MOZ_COLOR_CFLAGS)",
                "WASM_CXXFLAGS = $(COMPUTED_WASM_CXXFLAGS) $(_DEPEND_CFLAGS)"
                " $(MOZ_COLOR_CFLAGS)",
            ],
        )
        self.assertEqual(list(COMPILE_DESCRIPTIONS), sorted(COMPILE_DESCRIPTIONS))

    def _link_flags(self, substs):
        env = self._get_environment("sources", substs=substs)
        env = self._consume("sources", RecursiveMakeBackend, env=env)
        with open(mozpath.join(env.topobjdir, "config", "link-flags.mk")) as fh:
            return fh.read().splitlines()

    def test_link_flags(self):
        self.assertEqual(
            self._link_flags({}),
            [
                "HOST_PROGRAM_LINK_FLAGS = $(HOST_LDFLAGS)",
                "HOST_SHARED_LIBRARY_LINK_FLAGS = $(HOST_LDFLAGS)",
                "PROGRAM_LINK_FLAGS = $(WIN32_EXE_LDFLAGS) $(LDFLAGS)"
                " $(PROGRAM_LDFLAGS) $(MOZ_PROGRAM_LDFLAGS)",
                "SHARED_LIBRARY_LINK_FLAGS = $(DSO_LDOPTS) $(RELRHACK_LDFLAGS)"
                " $(LDFLAGS) $(EXTRA_DSO_LDOPTS)",
            ],
        )
        self.assertEqual(list(LINK_DESCRIPTIONS), sorted(LINK_DESCRIPTIONS))

    def test_link_flags_host_linker(self):
        self.assertEqual(
            self._link_flags({"HOST_CC_TYPE": "clang-cl", "HOST_OS_ARCH": "WINNT"})[:2],
            [
                "HOST_PROGRAM_LINK_FLAGS = $(WIN32_EXE_LDFLAGS)"
                " $(HOST_LINKER_LIBPATHS) $(HOST_LDFLAGS)",
                "HOST_SHARED_LIBRARY_LINK_FLAGS = $(HOST_LINKER_LIBPATHS)"
                " $(HOST_LDFLAGS)",
            ],
        )

    def test_sources(self):
        """Ensure SOURCES, HOST_SOURCES and WASM_SOURCES are handled properly."""
        env = self._consume("sources", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = {
            "ASFILES": ["ASFILES += $(srcdir)/bar.s", "ASFILES += $(srcdir)/foo.asm"],
            "CMMSRCS": ["CMMSRCS += $(srcdir)/fuga.mm", "CMMSRCS += $(srcdir)/hoge.mm"],
            "CSRCS": ["CSRCS += $(srcdir)/baz.c", "CSRCS += $(srcdir)/qux.c"],
            "HOST_CPPSRCS": [
                "HOST_CPPSRCS += $(srcdir)/bar.cpp",
                "HOST_CPPSRCS += $(srcdir)/foo.cpp",
            ],
            "HOST_CSRCS": [
                "HOST_CSRCS += $(srcdir)/baz.c",
                "HOST_CSRCS += $(srcdir)/qux.c",
            ],
            "SSRCS": ["SSRCS += $(srcdir)/titi.S", "SSRCS += $(srcdir)/toto.S"],
            "WASM_CSRCS": ["WASM_CSRCS += $(srcdir)/baz.c"],
            "WASM_CPPSRCS": ["WASM_CPPSRCS += $(srcdir)/bar.cpp"],
        }

        for var, val in expected.items():
            found = [str for str in lines if str.startswith(var)]
            self.assertEqual(found, val)

    def test_exports_artifact_build(self):
        env = self._get_environment("exports", substs={"MOZ_ARTIFACT_BUILDS": "1"})
        env = self._consume("exports", RecursiveMakeBackend, env=env)

        self.assertFalse(
            os.path.exists(
                mozpath.join(
                    env.topobjdir, "_build_manifests", "install", "dist_include"
                )
            )
        )

    def test_exports(self):
        """Ensure EXPORTS is handled properly."""
        env = self._consume("exports", RecursiveMakeBackend)

        # EXPORTS files should appear in the dist_include install manifest.
        m = InstallManifest(
            path=mozpath.join(
                env.topobjdir, "_build_manifests", "install", "dist_include"
            )
        )
        self.assertEqual(len(m), 7)
        self.assertIn("foo.h", m)
        self.assertIn("mozilla/mozilla1.h", m)
        self.assertIn("mozilla/dom/dom2.h", m)

    def test_js_shell_archive(self):
        """Ensure JS_SHELL_ARCHIVE_FILES is handled properly."""
        env = self._consume("js-shell-archive", RecursiveMakeBackend)

        manifest_path = mozpath.join(env.topobjdir, "jsshell-archive.list")
        with open(manifest_path) as fh:
            manifest_lines = fh.read().splitlines()
        self.assertEqual(
            manifest_lines, ["js", "libmozglue.so", "llvm-symbolizer", "fuzz-tests"]
        )

        top_backend = open(mozpath.join(env.topobjdir, "backend.mk")).read()
        self.assertNotIn("jsshell-archive", top_backend)

    def test_macos_bundle(self):
        """Ensure MACOS_BUNDLES is handled properly."""
        env = self._consume("macos-bundle", RecursiveMakeBackend)

        spec_path = mozpath.join(env.topobjdir, "dist_bin_Test.app.bundle.json")
        with open(spec_path) as fh:
            spec = json.load(fh)
        self.assertEqual(spec["lproj"], "English.lproj")
        self.assertTrue(spec["bundle"].endswith("dist/bin/Test.app"))
        self.assertTrue(spec["skeleton"].endswith("macos-bundle/skeleton"))
        self.assertTrue(spec["info_plist"].endswith("Info.plist"))
        self.assertTrue(spec["strings"].endswith("InfoPlist.strings"))
        self.assertEqual(len(spec["binaries"]), 1)
        self.assertEqual(spec["binaries"][0][1], "test-bin")
        self.assertEqual(len(spec["extra_files"]), 1)
        self.assertEqual(spec["extra_files"][0][1], "Frameworks/Extra.framework/Extra")
        self.assertEqual(len(spec["copies"]), 1)
        self.assertTrue(spec["copies"][0].endswith("dist/bin/Test-copy.app"))

        with open(mozpath.join(env.topobjdir, "dist_Staged.app.bundle.json")) as fh:
            staged = json.load(fh)
        self.assertTrue(staged["stage"].endswith("dist/bin"))
        self.assertTrue(staged["macos_files"].endswith("macos-files.txt"))
        self.assertTrue(staged["macos_copy_files"].endswith("macos-copy.in"))
        self.assertEqual(
            staged["moves"],
            [["ChannelPrefs.framework", "Frameworks/ChannelPrefs.framework"]],
        )
        self.assertEqual(staged["pkginfo"], "APPLMOZB")

        # A bundle that shares a basename with another in the same directory
        # gets its own spec rather than clobbering it.
        with open(mozpath.join(env.topobjdir, "dist_other_Test.app.bundle.json")) as fh:
            other = json.load(fh)
        self.assertTrue(other["bundle"].endswith("dist/other/Test.app"))

        objdir = mozpath.normsep(env.topobjdir)
        with open(mozpath.join(env.topobjdir, "macos-bundles.json")) as fh:
            self.assertEqual(
                json.load(fh),
                {
                    "bundles": [
                        {
                            "spec": f"{objdir}/dist_Staged.app.bundle.json",
                            "stage": True,
                        },
                        {
                            "spec": f"{objdir}/dist_bin_Test.app.bundle.json",
                            "stage": False,
                        },
                        {
                            "spec": f"{objdir}/dist_other_Test.app.bundle.json",
                            "stage": False,
                        },
                    ]
                },
            )

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        backend = open(backend_path).read()
        self.assertIn("py_action,assemble_macos_bundle Test.app", backend)
        self.assertIn("dist_bin_Test.app.bundle.json", backend)
        self.assertIn("py_action,assemble_macos_bundle Staged.app", backend)
        self.assertIn("tools repackage::", backend)
        self.assertIn(".PHONY: repackage", backend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        root_deps = [l.strip() for l in open(root_deps_path).readlines()]
        self.assertIn("libs: gen/pre-compile", root_deps)

    def test_generated_files(self):
        """Ensure GENERATED_FILES is handled properly."""
        env = self._consume("generated-files", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "PRE_COMPILE_TARGETS += $(MDDEPDIR)/bar.c.stub",
            "bar.c: $(MDDEPDIR)/bar.c.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/bar.c.pp",
            "$(MDDEPDIR)/bar.c.stub: %s/generate-bar.py backend.mk" % env.topsrcdir,
            "$(REPORT_BUILD)",
            "$(call py_action,file_generate bar.c,%s/generate-bar.py baz bar.c $(MDDEPDIR)/bar.c.pp $(MDDEPDIR)/bar.c.stub --plain '--spaces=a b c' --commas=a$(comma)b$(comma)c)"  # noqa
            % env.topsrcdir,
            "@$(TOUCH) $@",
            "",
            "EXPORT_TARGETS += $(MDDEPDIR)/foo.h.stub",
            "foo.h: $(MDDEPDIR)/foo.h.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/foo.h.pp",
            "$(MDDEPDIR)/foo.h.stub: %s/generate-foo.py $(srcdir)/foo-data"
            % (env.topsrcdir),
            "$(REPORT_BUILD)",
            "$(call py_action,file_generate foo.h,%s/generate-foo.py main foo.h $(MDDEPDIR)/foo.h.pp $(MDDEPDIR)/foo.h.stub $(srcdir)/foo-data)"  # noqa
            % (env.topsrcdir),
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines, expected)

    def test_generated_files_extra_deps(self):
        """Ensure GENERATED_FILES extra_deps are handled properly."""
        env = self._consume("generated-files-extra-deps", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "consumer", "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "PRE_COMPILE_TARGETS += $(MDDEPDIR)/consumer.c.stub",
            "consumer.c: $(MDDEPDIR)/consumer.c.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/consumer.c.pp",
            "$(MDDEPDIR)/consumer.c.stub: "
            f"{env.topsrcdir}/consumer/generate-consumer.py "
            "$(srcdir)/input-data "
            "$(srcdir)/source-extra "
            "$(DEPTH)/producer/producer.c",
            "$(REPORT_BUILD)",
            "$(call py_action,file_generate consumer.c,"
            f"{env.topsrcdir}/consumer/generate-consumer.py main "
            "consumer.c $(MDDEPDIR)/consumer.c.pp "
            "$(MDDEPDIR)/consumer.c.stub $(srcdir)/input-data)",
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines, expected)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        lines = [l.strip() for l in open(root_deps_path).readlines()]
        self.assertIn("consumer/pre-compile: producer/pre-compile", lines)

    def test_generated_files_extra_deps_root(self):
        env = self._consume("generated-files-extra-deps-root", RecursiveMakeBackend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        with open(root_deps_path) as fh:
            lines = [l.strip() for l in fh.readlines()]
        self.assertIn("consumer/pre-compile: generated-header.h", lines)
        self.assertNotIn("consumer/pre-compile: export", lines)

    def test_generated_files_inputs_root(self):
        env = self._consume("generated-files-inputs-root", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "root-deps.mk")) as fh:
            rules = [l.strip() for l in fh if "input.txt" in l]
        self.assertEqual(rules, [])

    def test_generated_files_host_tool(self):
        env = self._consume("generated-files-host-tool", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "data", "backend.mk")
        with open(backend_path) as fh:
            lines = [l.strip() for l in fh.readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "PRE_COMPILE_TARGETS += $(MDDEPDIR)/big.dat.stub",
            "big.dat: $(MDDEPDIR)/big.dat.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/big.dat.pp",
            "$(MDDEPDIR)/big.dat.stub: "
            f"{env.topsrcdir}/data/convert.py "
            "$(srcdir)/little.dat "
            "$(DEPTH)/dist/host/bin/tool",
            "$(REPORT_BUILD)",
            "$(call py_action,file_generate big.dat,"
            f"{env.topsrcdir}/data/convert.py main "
            "big.dat $(MDDEPDIR)/big.dat.pp "
            "$(MDDEPDIR)/big.dat.stub $(srcdir)/little.dat)",
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines[: len(expected)], expected)

        root_backend_path = mozpath.join(env.topobjdir, "backend.mk")
        with open(root_backend_path) as fh:
            self.assertNotIn("big.dat", fh.read())

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        with open(root_deps_path) as fh:
            lines = [l.strip() for l in fh.readlines()]
        self.assertIn("data/pre-compile: tool/host", lines)
        self.assertIn("data/target-objects: data/pre-compile", lines)

    def test_resolve_targets(self):
        self.assertEqual(
            RecursiveMakeBackend.resolve_targets([
                "gtest",
                "recurse_gtest",
                "binaries",
            ]),
            ["recurse_gtest", "recurse_gtest", "binaries"],
        )
        self.assertEqual(
            RecursiveMakeBackend.resolve_targets(["syms"]), ["recurse_syms"]
        )

        hybrid = get_backend_class("FasterMake+RecursiveMake")
        self.assertEqual(hybrid.resolve_targets(["gtest"]), ["recurse_gtest"])
        self.assertEqual(
            RecursiveMakeBackend.resolve_targets(["analysis-prereqs"]),
            ["pre-export", "export", "pre-compile"],
        )
        self.assertEqual(
            RecursiveMakeBackend.resolve_targets(["rust-prereqs"]),
            ["pre-export", "export"],
        )
        self.assertEqual(
            RecursiveMakeBackend.resolve_targets(["rust-prereqs", "uniffi-target"]),
            ["pre-export", "export", "recurse_uniffi-target"],
        )
        self.assertEqual(
            RecursiveMakeBackend.resolve_targets(["rust-prereqs", "rusttests"]),
            ["pre-export", "export", "recurse_rusttests"],
        )

    def test_resolve_targets_sorted(self):
        targets = RecursiveMakeBackend.TARGETS
        self.assertEqual(list(targets), sorted(targets))

    def test_generated_files_pre_export(self):
        env = self._get_environment(
            "generated-files-pre-export", substs={"MOZ_WIDGET_TOOLKIT": "android"}
        )
        self._consume("generated-files-pre-export", RecursiveMakeBackend, env=env)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        with open(backend_path) as fh:
            lines = [l.strip() for l in fh.readlines()]
        self.assertIn("app/pre-export: app/$(MDDEPDIR)/Generated.java.stub", lines)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        with open(root_deps_path) as fh:
            lines = [l.strip() for l in fh.readlines()]
        self.assertIn("recurse_pre-export: app/pre-export", lines)

        env = self._consume("generated-files-pre-export", RecursiveMakeBackend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        with open(root_deps_path) as fh:
            self.assertNotIn("recurse_pre-export", fh.read())

    def test_generated_files_force(self):
        """Ensure GENERATED_FILES with .force is handled properly."""
        env = self._consume("generated-files-force", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "PRE_COMPILE_TARGETS += $(MDDEPDIR)/bar.c.stub",
            "bar.c: $(MDDEPDIR)/bar.c.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/bar.c.pp",
            "$(MDDEPDIR)/bar.c.stub: %s/generate-bar.py FORCE" % env.topsrcdir,
            "$(REPORT_BUILD)",
            "$(call py_action,file_generate bar.c,%s/generate-bar.py baz bar.c $(MDDEPDIR)/bar.c.pp $(MDDEPDIR)/bar.c.stub)"  # noqa
            % env.topsrcdir,
            "@$(TOUCH) $@",
            "",
            "PRE_COMPILE_TARGETS += $(MDDEPDIR)/foo.c.stub",
            "foo.c: $(MDDEPDIR)/foo.c.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/foo.c.pp",
            "$(MDDEPDIR)/foo.c.stub: %s/generate-foo.py $(srcdir)/foo-data"
            % (env.topsrcdir),
            "$(REPORT_BUILD)",
            "$(call py_action,file_generate foo.c,%s/generate-foo.py main foo.c $(MDDEPDIR)/foo.c.pp $(MDDEPDIR)/foo.c.stub $(srcdir)/foo-data)"  # noqa
            % (env.topsrcdir),
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines, expected)

    def test_localized_generated_files(self):
        """Ensure LOCALIZED_GENERATED_FILES is handled properly."""
        env = self._consume("localized-generated-files", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "MISC_TARGETS += $(MDDEPDIR)/foo.xyz.stub",
            "foo.xyz: $(MDDEPDIR)/foo.xyz.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/foo.xyz.pp",
            f"$(MDDEPDIR)/foo.xyz.stub: {env.topsrcdir}/generate-foo.py {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input $(if $(IS_LANGUAGE_REPACK),FORCE)",  # noqa
            "$(REPORT_BUILD)",
            f"$(call py_action,file_generate foo.xyz,--locale=$(AB_CD) {env.topsrcdir}/generate-foo.py main foo.xyz $(MDDEPDIR)/foo.xyz.pp $(MDDEPDIR)/foo.xyz.stub {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input)",  # noqa
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines, expected)

        # The output is generated where it was declared and installed from the
        # top level Makefile, so the install depends on it.
        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "install", "dist_bin")
        )
        reg = FileRegistry()
        m.populate_registry(reg)
        self.assertIn("foo.xyz", reg.paths())

        root_deps = mozpath.join(env.topobjdir, "root-deps.mk")
        rule = [
            l for l in open(root_deps).readlines() if l.startswith("install-dist/bin:")
        ]
        self.assertEqual(len(rule), 1)
        self.assertIn("$(DEPTH)/foo.xyz", rule[0])

    def test_a_localized_generated_output_is_reachable_from_the_top_level_makefile(
        self,
    ):
        """A localized install runs from the top level Makefile, so the rule
        producing what it installs cannot live only in the declaring directory.
        """
        env = self._consume("localized-generated-root", RecursiveMakeBackend)

        root = open(mozpath.join(env.topobjdir, "backend.mk")).read()
        self.assertIn("made.txt", root)

        directory = open(mozpath.join(env.topobjdir, "sub", "backend.mk")).read()
        self.assertNotIn("made.txt", directory)

        root_deps = mozpath.join(env.topobjdir, "root-deps.mk")
        rule = [
            l for l in open(root_deps).readlines() if l.startswith("install-dist/bin:")
        ]
        self.assertEqual(len(rule), 1)
        self.assertIn("$(DEPTH)/sub/made.txt", rule[0])

        self.assertIn(f" {env.topsrcdir}/sub/en-US/input.txt ", root)

    def test_localized_generated_files_locale(self):
        env = self._get_environment(
            "localized-generated-files",
            substs={"MOZ_UI_LOCALE": "fr", "L10NBASEDIR": "/l10n"},
        )
        env = self._consume("localized-generated-files", RecursiveMakeBackend, env=env)

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            rule = [l.strip() for l in fh if l.startswith("$(MDDEPDIR)/foo.xyz.stub:")]
        self.assertEqual(
            rule,
            [
                f"$(MDDEPDIR)/foo.xyz.stub: {env.topsrcdir}/generate-foo.py"
                " /l10n/fr/localized-input $(srcdir)/non-localized-input"
                " $(if $(IS_LANGUAGE_REPACK),FORCE)"
            ],
        )

    def test_localized_generated_files_locale_locales_dir(self):
        env = self._get_environment(
            "localized-generated-files-AB_CD",
            substs={"MOZ_UI_LOCALE": "fr", "L10NBASEDIR": "/l10n"},
        )
        env = self._consume(
            "localized-generated-files-AB_CD", RecursiveMakeBackend, env=env
        )

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            inputs = [
                l.split()[2] for l in fh if l.startswith("$(MDDEPDIR)/") and ": " in l
            ]
        self.assertEqual(
            inputs,
            [
                "/l10n/fr/localized-input",
                "/l10n/fr/inner/localized-input",
                "/l10n/fr/localized-input",
            ],
        )

    def test_localized_generated_files_force(self):
        """Ensure LOCALIZED_GENERATED_FILES with .force is handled properly."""
        env = self._consume("localized-generated-files-force", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "MISC_TARGETS += $(MDDEPDIR)/foo.xyz.stub",
            "foo.xyz: $(MDDEPDIR)/foo.xyz.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/foo.xyz.pp",
            f"$(MDDEPDIR)/foo.xyz.stub: {env.topsrcdir}/generate-foo.py {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input $(if $(IS_LANGUAGE_REPACK),FORCE)",  # noqa
            "$(REPORT_BUILD)",
            f"$(call py_action,file_generate foo.xyz,--locale=$(AB_CD) {env.topsrcdir}/generate-foo.py main foo.xyz $(MDDEPDIR)/foo.xyz.pp $(MDDEPDIR)/foo.xyz.stub {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input)",  # noqa
            "@$(TOUCH) $@",
            "",
            "MISC_TARGETS += $(MDDEPDIR)/abc.xyz.stub",
            "abc.xyz: $(MDDEPDIR)/abc.xyz.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/abc.xyz.pp",
            f"$(MDDEPDIR)/abc.xyz.stub: {env.topsrcdir}/generate-foo.py {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input FORCE",  # noqa
            "$(REPORT_BUILD)",
            f"$(call py_action,file_generate abc.xyz,--locale=$(AB_CD) {env.topsrcdir}/generate-foo.py main abc.xyz $(MDDEPDIR)/abc.xyz.pp $(MDDEPDIR)/abc.xyz.stub {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input)",  # noqa
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines, expected)

    def test_localized_generated_files_AB_CD(self):
        """Ensure LOCALIZED_GENERATED_FILES is handled properly
        when {AB_CD} and {AB_rCD} are used."""
        env = self._consume("localized-generated-files-AB_CD", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "MISC_TARGETS += $(MDDEPDIR)/foo$(AB_CD).xyz.stub",
            "foo$(AB_CD).xyz: $(MDDEPDIR)/foo$(AB_CD).xyz.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/foo$(AB_CD).xyz.pp",
            f"$(MDDEPDIR)/foo$(AB_CD).xyz.stub: {env.topsrcdir}/generate-foo.py {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input $(if $(IS_LANGUAGE_REPACK),FORCE)",  # noqa
            "$(REPORT_BUILD)",
            f"$(call py_action,file_generate foo$(AB_CD).xyz,--locale=$(AB_CD) {env.topsrcdir}/generate-foo.py main foo$(AB_CD).xyz $(MDDEPDIR)/foo$(AB_CD).xyz.pp $(MDDEPDIR)/foo$(AB_CD).xyz.stub {env.topsrcdir}/en-US/localized-input $(srcdir)/non-localized-input)",  # noqa
            "@$(TOUCH) $@",
            "",
            "bar$(AB_rCD).xyz: $(MDDEPDIR)/bar$(AB_rCD).xyz.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/bar$(AB_rCD).xyz.pp",
            f"$(MDDEPDIR)/bar$(AB_rCD).xyz.stub: {env.topsrcdir}/generate-foo.py {env.topsrcdir}/inner/locales/en-US/localized-input $(srcdir)/non-localized-input $(if $(IS_LANGUAGE_REPACK),FORCE)",  # noqa
            "$(REPORT_BUILD)",
            f"$(call py_action,file_generate bar$(AB_rCD).xyz,--locale=$(AB_CD) {env.topsrcdir}/generate-foo.py main bar$(AB_rCD).xyz $(MDDEPDIR)/bar$(AB_rCD).xyz.pp $(MDDEPDIR)/bar$(AB_rCD).xyz.stub {env.topsrcdir}/inner/locales/en-US/localized-input $(srcdir)/non-localized-input)",  # noqa
            "@$(TOUCH) $@",
            "",
            "zot$(AB_rCD).xyz: $(MDDEPDIR)/zot$(AB_rCD).xyz.stub ;",
            "EXTRA_MDDEPEND_FILES += $(MDDEPDIR)/zot$(AB_rCD).xyz.pp",
            f"$(MDDEPDIR)/zot$(AB_rCD).xyz.stub: {env.topsrcdir}/generate-foo.py {env.topsrcdir}/locales/en-US/localized-input $(srcdir)/non-localized-input $(if $(IS_LANGUAGE_REPACK),FORCE)",  # noqa
            "$(REPORT_BUILD)",
            f"$(call py_action,file_generate zot$(AB_rCD).xyz,--locale=$(AB_CD) {env.topsrcdir}/generate-foo.py main zot$(AB_rCD).xyz $(MDDEPDIR)/zot$(AB_rCD).xyz.pp $(MDDEPDIR)/zot$(AB_rCD).xyz.stub {env.topsrcdir}/locales/en-US/localized-input $(srcdir)/non-localized-input)",  # noqa
            "@$(TOUCH) $@",
            "",
        ]

        self.maxDiff = None
        self.assertEqual(lines, expected)

    def test_exports_generated(self):
        """Ensure EXPORTS that are listed in GENERATED_FILES
        are handled properly."""
        env = self._consume("exports-generated", RecursiveMakeBackend)

        # EXPORTS files should appear in the dist_include install manifest.
        m = InstallManifest(
            path=mozpath.join(
                env.topobjdir, "_build_manifests", "install", "dist_include"
            )
        )
        self.assertEqual(len(m), 8)
        self.assertIn("foo.h", m)
        self.assertIn("mozilla/mozilla1.h", m)
        self.assertIn("mozilla/dom/dom1.h", m)
        self.assertIn("gfx/gfx.h", m)
        self.assertIn("bar.h", m)
        self.assertIn("mozilla/mozilla2.h", m)
        self.assertIn("mozilla/dom/dom2.h", m)
        self.assertIn("mozilla/dom/dom3.h", m)
        # EXPORTS files that are also GENERATED_FILES should be handled as
        # INSTALL_TARGETS.
        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]
        expected = [
            "include $(topsrcdir)/config/AB_rCD.mk",
            "dist_include_FILES += bar.h",
            "dist_include_DEST := $(DEPTH)/dist/include/",
            "dist_include_TARGET := export",
            "INSTALL_TARGETS += dist_include",
            "dist_include_mozilla_FILES += mozilla2.h",
            "dist_include_mozilla_DEST := $(DEPTH)/dist/include/mozilla",
            "dist_include_mozilla_TARGET := export",
            "INSTALL_TARGETS += dist_include_mozilla",
            "dist_include_mozilla_dom_FILES += dom2.h",
            "dist_include_mozilla_dom_FILES += dom3.h",
            "dist_include_mozilla_dom_DEST := $(DEPTH)/dist/include/mozilla/dom",
            "dist_include_mozilla_dom_TARGET := export",
            "INSTALL_TARGETS += dist_include_mozilla_dom",
        ]
        self.maxDiff = None
        self.assertEqual(lines, expected)

    def test_objdir_files_rename(self):
        """OBJDIR_FILES entries install through one manifest for the directory
        and tier, renaming when a (source, target_basename) tuple is given."""
        env = self._consume("objdir-files-rename", RecursiveMakeBackend)

        manifest = "$(topobjdir)/_build_manifests/built/misc"
        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = open(backend_path).read().splitlines()
        self.assertEqual(lines.count(f"misc:: {manifest}.track"), 1)
        self.assertEqual(
            lines.count(
                f"\t$(call py_action,process_install_manifest misc,"
                f"--track {manifest}.track $(topobjdir) {manifest})"
            ),
            1,
        )
        self.assertEqual(lines.count("\t@$(TOUCH) $@"), 1)
        self.assertEqual(
            [l for l in lines if l.startswith(f"{manifest}.track:")],
            [
                f"{manifest}.track: {manifest}",
                f"{manifest}.track: bar",
                f"{manifest}.track: baz",
            ],
        )

        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "built", "misc")
        )
        registry = FileRegistry()
        m.populate_registry(registry)
        self.assertEqual(
            {dest: f.path for dest, f in registry},
            {
                "_tests/foo/renamed": mozpath.join(env.topobjdir, "bar"),
                "_tests/foo/baz": mozpath.join(env.topobjdir, "baz"),
            },
        )

    def _file_installs(self, name):
        env, objs = self._emit(name)
        return env, sorted(
            (
                kind,
                tuple(map(str, source)) if kind == "pattern" else source.full_path,
                dest,
            )
            for obj in objs
            if isinstance(obj, FinalTargetFiles)
            for kind, source, dest in file_installs(obj, obj.files)
        )

    def test_file_installs(self):
        env, installs = self._file_installs("exports-generated")
        src, obj = env.topsrcdir, env.topobjdir
        self.assertEqual(
            installs,
            [
                ("built", f"{obj}/bar.h", "dist/include/bar.h"),
                ("built", f"{obj}/dom2.h", "dist/include/mozilla/dom/dom2.h"),
                ("built", f"{obj}/dom3.h", "dist/include/mozilla/dom/dom3.h"),
                ("built", f"{obj}/mozilla2.h", "dist/include/mozilla/mozilla2.h"),
                ("link", f"{src}/dom1.h", "dist/include/mozilla/dom/dom1.h"),
                ("link", f"{src}/foo.h", "dist/include/foo.h"),
                ("link", f"{src}/gfx.h", "dist/include/gfx/gfx.h"),
                ("link", f"{src}/mozilla1.h", "dist/include/mozilla/mozilla1.h"),
            ],
        )

    def test_file_installs_wildcard(self):
        env, installs = self._file_installs("final-target-files-wildcard")
        self.assertEqual(
            installs, [("pattern", (env.topsrcdir, "*.xyz"), "dist/bin/foo")]
        )

    def test_install_manifest_base(self):
        self.assertEqual(install_manifest_base("_tests/x"), "_tests")
        with self.assertRaisesRegex(Exception, "^Cannot install to foo$"):
            install_manifest_base("foo")
        with self.assertRaisesRegex(
            Exception, "^Cannot install localized files to _tests/x$"
        ):
            install_manifest_base("_tests/x", localized=True)

    def test_objdir_pp_files(self):
        env = self._consume("objdir-pp-files", RecursiveMakeBackend)

        built = "$(topobjdir)/_build_manifests/built"
        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            lines = [
                l
                for l in fh.read().splitlines()
                if "misc.track" in l or l.startswith(("ifeq", "endif"))
            ]
        self.assertEqual(
            lines,
            [
                f"misc:: {built}/misc.track",
                f"{built}/misc.track: {built}/misc",
                "\t$(call py_action,process_install_manifest misc,"
                f"--track {built}/misc.track $(topobjdir) {built}/misc)",
                f"{built}/misc.track: $(srcdir)/bar.in",
                f"foo/bar: {built}/misc.track ;",
                "ifeq (,$(wildcard foo/bar))",
                f"{built}/misc.track: FORCE",
                "endif",
                f"{built}/misc.track: $(srcdir)/extra",
            ],
        )

        with open(mozpath.join(env.topobjdir, "dir", "backend.mk")) as fh:
            lines = [l for l in fh.read().splitlines() if "misc.track" in l]
        self.assertEqual(
            lines,
            [
                f"misc:: {built}/dir/misc.track",
                f"{built}/dir/misc.track: {built}/dir/misc",
                "\t$(call py_action,process_install_manifest dir/misc,"
                f"--track {built}/dir/misc.track $(topobjdir) {built}/dir/misc)",
                f"{built}/dir/misc.track: $(srcdir)/qux.in",
            ],
        )

        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "built", "misc")
        )
        registry = FileRegistry()
        m.populate_registry(registry)
        [(dest, f)] = registry
        self.assertEqual(
            (dest, f.path, f.depfile, f.defines["FOO"]),
            (
                "foo/bar",
                mozpath.join(env.topsrcdir, "bar.in"),
                mozpath.join(env.topobjdir, ".deps", "foo", "bar.pp"),
                1,
            ),
        )

    def test_resources(self):
        """Ensure RESOURCE_FILES is handled properly."""
        env = self._consume("resources", RecursiveMakeBackend)

        # RESOURCE_FILES should appear in the dist_bin install manifest.
        m = InstallManifest(
            path=os.path.join(env.topobjdir, "_build_manifests", "install", "dist_bin")
        )
        self.assertEqual(len(m), 10)
        self.assertIn("res/foo.res", m)
        self.assertIn("res/fonts/font1.ttf", m)
        self.assertIn("res/fonts/desktop/desktop2.ttf", m)

        self.assertIn("res/bar.res.in", m)
        self.assertIn("res/tests/test.manifest", m)
        self.assertIn("res/tests/extra.manifest", m)

    def test_test_manifests_files_written(self):
        """Ensure test manifests get turned into files."""
        env = self._consume("test-manifests-written", RecursiveMakeBackend)

        tests_dir = mozpath.join(env.topobjdir, "_tests")
        m_master = mozpath.join(
            tests_dir, "testing", "mochitest", "tests", "mochitest.toml"
        )
        x_master = mozpath.join(tests_dir, "xpcshell", "xpcshell.toml")
        self.assertTrue(os.path.exists(m_master))
        self.assertTrue(os.path.exists(x_master))

        lines = [l.strip() for l in open(x_master).readlines()]
        self.assertEqual(
            lines,
            [
                "# THIS FILE WAS AUTOMATICALLY GENERATED. DO NOT MODIFY BY HAND.",
                "",
                '["include:dir1/xpcshell.toml"]',
                '["include:xpcshell.toml"]',
            ],
        )

    def test_test_manifest_pattern_matches_recorded(self):
        """Pattern matches in test manifests' support-files should be recorded."""
        env = self._consume("test-manifests-written", RecursiveMakeBackend)
        m = InstallManifest(
            path=mozpath.join(
                env.topobjdir, "_build_manifests", "install", "_test_files"
            )
        )

        # This is not the most robust test in the world, but it gets the job
        # done.
        entries = [e for e in m._dests.keys() if "**" in e]
        self.assertEqual(len(entries), 1)
        self.assertIn("support/**", entries[0])

    def test_test_manifest_deffered_installs_written(self):
        """Shared support files are written to their own data file by the backend."""
        env = self._consume("test-manifest-shared-support", RecursiveMakeBackend)

        # First, read the generated for toml manifest contents.
        test_files_manifest = mozpath.join(
            env.topobjdir, "_build_manifests", "install", "_test_files"
        )
        m = InstallManifest(path=test_files_manifest)

        # Then, synthesize one from the test-installs.pkl file. This should
        # allow us to re-create a subset of the above.
        env = self._consume("test-manifest-shared-support", TestManifestBackend)
        test_installs_path = mozpath.join(env.topobjdir, "test-installs.pkl")

        with open(test_installs_path, "rb") as fh:
            test_installs = pickle.load(fh)

        self.assertEqual(
            set(test_installs.keys()),
            set(["child/test_sub.js", "child/data/**", "child/another-file.sjs"]),
        )
        for key in test_installs.keys():
            self.assertIn(key, test_installs)

        synthesized_manifest = InstallManifest()
        for item, installs in test_installs.items():
            for install_info in installs:
                if len(install_info) == 3:
                    synthesized_manifest.add_pattern_link(*install_info)
                if len(install_info) == 2:
                    synthesized_manifest.add_link(*install_info)

        self.assertEqual(len(synthesized_manifest), 3)
        for item, info in synthesized_manifest._dests.items():
            self.assertIn(item, m)
            self.assertEqual(info, m._dests[item])

    def test_xpidl_generation(self):
        """Ensure xpidl files and directories are written out."""
        env = self._consume("xpidl", RecursiveMakeBackend)

        # Install manifests should contain entries.
        install_dir = mozpath.join(env.topobjdir, "_build_manifests", "install")
        self.assertTrue(os.path.isfile(mozpath.join(install_dir, "xpidl")))

        m = InstallManifest(path=mozpath.join(install_dir, "xpidl"))
        self.assertIn(".deps/my_module.pp", m)

        m = InstallManifest(path=mozpath.join(install_dir, "xpidl"))
        self.assertIn("my_module.xpt", m)

        m = InstallManifest(path=mozpath.join(install_dir, "dist_include"))
        self.assertIn("foo.h", m)

        p = mozpath.join(env.topobjdir, "config/makefiles/xpidl")
        self.assertTrue(os.path.isdir(p))

        self.assertTrue(os.path.isfile(mozpath.join(p, "Makefile")))

        with open(mozpath.join(p, "my_module.idls.txt")) as fh:
            self.assertEqual(
                fh.read().splitlines(),
                [f"{env.topsrcdir}/bar.idl", f"{env.topsrcdir}/foo.idl"],
            )

        process_py = "$(topsrcdir)/python/mozbuild/mozbuild/action/xpidl-process.py"
        code_gen_py = "$(topsrcdir)/xpcom/reflect/xptinfo/xptcodegen.py"
        generated_files = (
            "$(topobjdir)/xpcom/reflect/xptinfo/xptdata.cpp $(DIST)/include/xptdata.h"
        )
        with open(mozpath.join(p, "backend.mk")) as fh:
            self.assertEqual(
                fh.read().splitlines()[2:],
                [
                    "xpt_files := my_module.xpt",
                    "%.xpt: %.idls.txt",
                    "\t$(REPORT_BUILD)",
                    "\t$(call py_action,xpidl-process $@,--depsdir .deps"
                    " --bindings-conf $(topsrcdir)/dom/bindings/Bindings.conf"
                    f" -I {env.topsrcdir}"
                    " $(DIST)/include $(DIST)/xpcrs $(@D)"
                    " $(basename $(notdir $@)) @$<)",
                    "EXPORT_TARGETS += xpidl",
                    f"xpidl:: {generated_files}",
                    f"{generated_files} : xptdata.stub ;",
                    f"$(xpt_files): {process_py} .deps/.mkdir.done"
                    " $(DIST)/include/.mkdir.done $(DIST)/xpcrs/.mkdir.done",
                    f"xptdata.stub : $(xpt_files) {code_gen_py}"
                    " $(topsrcdir)/xpcom/ds/tools/perfecthash.py",
                    "\t$(REPORT_BUILD)",
                    "\t$(call BUILDSTATUS,START_xpt xptdata.cpp xptdata.h)",
                    f"\t$(PYTHON3) {code_gen_py} {generated_files} $(xpt_files)",
                    "\t@touch $@",
                    "\t$(call BUILDSTATUS,END_xpt xptdata.cpp xptdata.h)",
                    "-include .deps/my_module.pp",
                    ".PHONY: xpidl",
                ],
            )

        with open(mozpath.join(env.topobjdir, "root.mk")) as fh:
            export_dirs = [l for l in fh.readlines() if l.startswith("export_dirs")]
        self.assertEqual(export_dirs, ["export_dirs := config/makefiles/xpidl\n"])

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            lines = fh.readlines()
        self.assertIn(
            "NONRECURSIVE_TARGETS_export_xpidl_DIRECTORY = "
            "$(DEPTH)/config/makefiles/xpidl\n",
            lines,
        )
        self.assertIn("NONRECURSIVE_TARGETS_export_xpidl_TARGETS += xpidl\n", lines)

    def test_xpidl_without_compile_environment(self):
        env = self._get_environment("xpidl-no-compile", srcdir_name="xpidl")
        self._consume("xpidl", RecursiveMakeBackend, env=env)

        install_dir = mozpath.join(env.topobjdir, "_build_manifests", "install")
        self.assertFalse(os.path.exists(mozpath.join(install_dir, "xpidl")))
        self.assertFalse(
            os.path.exists(mozpath.join(env.topobjdir, "config/makefiles/xpidl"))
        )

        with open(mozpath.join(env.topobjdir, "root.mk")) as fh:
            export_dirs = [l for l in fh.readlines() if l.startswith("export_dirs")]
        self.assertEqual(export_dirs, ["export_dirs := \n"])

    def _handle_webidl_build(self, **substs):
        env = self._get_environment("stub0", substs=substs)
        backend = RecursiveMakeBackend(env)

        bindings_dir = mozpath.join(env.topobjdir, "dom", "bindings")
        test_dir = mozpath.join(bindings_dir, "test")

        class FakeWebIDLCollection:
            srcdir = mozpath.join(env.topsrcdir, "dom", "bindings")
            objdir = bindings_dir
            topsrcdir = env.topsrcdir
            config = env

            def all_non_static_basenames(self):
                return ["GeneratedFooBinding.cpp"]

            def all_preprocessed_sources(self):
                return [mozpath.join(env.topsrcdir, "dom", "webidl", "Node.webidl")]

        unified_source_mapping = [
            ("UnifiedBindings0.cpp", ["FooBinding.cpp", "BarBinding.cpp"]),
        ]
        global_define_files = ["RegisterBindings.cpp"]

        backend._get_backend_file(FakeWebIDLCollection, test_dir)
        backend._handle_webidl_build(
            bindings_dir,
            unified_source_mapping,
            FakeWebIDLCollection(),
            expected_build_output_files=[
                mozpath.join(env.topobjdir, "dist/include/mozilla/dom/FooBinding.h"),
                mozpath.join(bindings_dir, "FooBinding.cpp"),
            ],
            global_define_files=global_define_files,
            test_sources=["TestBarBinding.cpp", "TestFooBinding.cpp"],
        )
        return (
            env,
            backend,
            backend
            ._backend_files[bindings_dir]
            .fh.getvalue()
            .decode()
            .splitlines()[2:],
            backend._backend_files[test_dir].fh.getvalue().decode().splitlines()[2:],
        )

    def test_webidl_build_writes_cppsrcs(self):
        env, backend, lines, test_lines = self._handle_webidl_build()

        self.assertFalse(
            os.path.exists(mozpath.join(env.topobjdir, "dom/bindings/webidlsrcs.mk"))
        )
        self.assertIn("dom/bindings", backend._no_skip["export"])
        self.assertEqual(
            lines,
            [
                "nonstatic_webidl_files := GeneratedFooBinding.cpp",
                f"Node.webidl: {env.topsrcdir}/dom/webidl/Node.webidl backend.mk "
                "Makefile $(DEPTH)/config/autoconf.mk $(topsrcdir)/config/config.mk",
                "\t$(RM) $@",
                "\t$(call py_action,preprocessor $@,$(DEFINES) $(ACDEFINES) $< -o $@)",
                "",
                "# We build files in 'unified' mode by including several files",
                "# together into a single source file.  This cuts down on",
                "# compilation times and debug information size.",
                "unified_binding_cpp_files := UnifiedBindings0.cpp",
                "",
                '# Make sometimes gets confused between "foo" and "$(CURDIR)/foo".',
                "# Help it out by explicitly specifiying dependencies.",
                "all_absolute_unified_files := \\",
                "  $(addprefix $(CURDIR)/,$(unified_binding_cpp_files))",
                "$(all_absolute_unified_files): $(CURDIR)/%: %",
                "CPPSRCS += RegisterBindings.cpp",
                "CPPSRCS += $(unified_binding_cpp_files)",
                "EXPORT_TARGETS += webidl.stub",
                "-include codegen.pp",
                "webidl.stub: file-lists.json $(nonstatic_webidl_files)",
                "\t$(call py_action,webidl $(relativesrcdir),$(srcdir),,)",
                "\t@$(TOUCH) $@",
            ],
        )
        self.assertEqual(
            test_lines,
            [
                "CPPSRCS += ../TestBarBinding.cpp",
                "CPPSRCS += ../TestFooBinding.cpp",
            ],
        )
        expected = InstallManifest()
        expected.add_optional_exists("mozilla/dom/FooBinding.h")
        self.assertEqual(backend._install_manifests["dist_include"], expected)

    def test_webidl_build_buildcache(self):
        _, _, lines, _ = self._handle_webidl_build(MOZ_USING_BUILDCACHE="1")
        self.assertEqual(
            lines[-2],
            "\t$(call py_action,webidl $(relativesrcdir),$(srcdir),,$(CCACHE))",
        )

    def test_test_support_files_tracked(self):
        env = self._consume("test-support-binaries-tracked", RecursiveMakeBackend)
        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "install", "_tests")
        )
        self.assertEqual(len(m), 4)
        self.assertIn("xpcshell/tests/mozbuildtest/test-library.dll", m)
        self.assertIn("xpcshell/tests/mozbuildtest/test-one.exe", m)
        self.assertIn("xpcshell/tests/mozbuildtest/test-two.exe", m)
        self.assertIn("xpcshell/tests/mozbuildtest/host-test-library.dll", m)

    def test_old_install_manifest_deleted(self):
        # Simulate an install manifest from a previous backend version. Ensure
        # it is deleted.
        env = self._get_environment("stub0")
        purge_dir = mozpath.join(env.topobjdir, "_build_manifests", "install")
        manifest_path = mozpath.join(purge_dir, "old_manifest")
        os.makedirs(purge_dir)
        m = InstallManifest()
        m.write(path=manifest_path)
        with open(
            mozpath.join(env.topobjdir, "backend.RecursiveMakeBackend"), "w"
        ) as f:
            f.write("%s\n" % manifest_path)

        self.assertTrue(os.path.exists(manifest_path))
        self._consume("stub0", RecursiveMakeBackend, env)
        self.assertFalse(os.path.exists(manifest_path))

    def test_install_manifests_written(self):
        env, objs = self._emit("stub0")
        backend = RecursiveMakeBackend(env)

        m = InstallManifest()
        backend._install_manifests["testing"] = m
        m.add_link(__file__, "self")
        backend.consume(objs)

        man_dir = mozpath.join(env.topobjdir, "_build_manifests", "install")
        self.assertTrue(os.path.isdir(man_dir))

        expected = ["testing"]
        for e in expected:
            full = mozpath.join(man_dir, e)
            self.assertTrue(os.path.exists(full))

            m2 = InstallManifest(path=full)
            self.assertEqual(m, m2)

    def _target_action_rules(self, env):
        with open(mozpath.join(env.topobjdir, "root-deps.mk")) as fh:
            lines = fh.read().splitlines()
        start = next(
            i
            for i, l in enumerate(lines)
            if l.startswith(".PHONY:") and "uploadsymbols" in l
        )
        return lines[start:]

    def test_target_actions(self):
        env = self._consume("stub0", RecursiveMakeBackend)

        self.assertEqual(
            self._target_action_rules(env),
            [
                ".PHONY: package-tests buildsymbols uploadsymbols "
                "package-generated-sources check package upload stage-package install "
                "package-compare",
                "package-tests:",
                "\t$(call py_action,package_tests,--ab-cd=$(AB_CD))",
                "buildsymbols:",
                "\t$(call py_action,package_symbols,)",
                "uploadsymbols:",
                "\t$(call py_action,package_symbols,--upload)",
                "package-generated-sources:",
                "\t$(call py_action,package_generated_sources,)",
                "check:",
                "\t$(call py_action,check_tests,)",
                "package:",
                "\t$(call py_action,package_configured,--mode=package --ab-cd=$(AB_CD))",
                "upload:",
                "\t$(call py_action,package_upload,--ab-cd=$(AB_CD))",
                "stage-package:",
                "\t$(call py_action,package_configured,--mode=stage --ab-cd=$(AB_CD))",
                "install:",
                "\t$(call py_action,package_configured,--mode=install --ab-cd=$(AB_CD))",
                "package-compare:",
                "\t$(call py_action,package_compare,)",
                "ifndef MOZ_AUTOMATION",
                "ifneq (,$(MOZ_CRASHREPORTER)$(MOZ_ENABLE_FULL_SYMBOLS))",
                "buildsymbols: recurse_syms",
                "endif",
                "endif",
            ],
        )

    def test_target_actions_js_standalone(self):
        env = self._get_environment("stub0", substs={"JS_STANDALONE": "1"})
        env = self._consume("stub0", RecursiveMakeBackend, env=env)

        self.assertEqual(
            self._target_action_rules(env)[0],
            ".PHONY: package-tests buildsymbols uploadsymbols "
            "package-generated-sources check package upload stage-package "
            "package-compare",
        )

    def test_ipdl_sources(self):
        env = self._get_environment("ipdl_sources")

        # Use the ipdl directory as the IPDL root for testing.
        ipdl_root = mozpath.join(env.topobjdir, "ipdl")

        # Make substs writable so we can set the value of IPDL_ROOT to reflect
        # the correct objdir.
        env.substs = dict(env.substs)
        env.substs["IPDL_ROOT"] = ipdl_root

        self._consume("ipdl_sources", RecursiveMakeBackend, env)

        self.assertFalse(os.path.exists(mozpath.join(ipdl_root, "ipdlsrcs.mk")))
        manifest_path = mozpath.join(ipdl_root, "backend.mk")
        lines = [l.strip() for l in open(manifest_path).readlines()]

        # Handle Windows paths correctly
        topsrcdir = mozpath.normsep(env.topsrcdir)
        ipdlsrcs_file_path = mozpath.join(ipdl_root, "ipdlsrcs.txt")

        static_ipdlsrcs = [
            f"{topsrcdir}/{path}"
            for path in (
                "bar/bar.ipdl",
                "bar/bar2.ipdlh",
                "foo/foo.ipdl",
                "foo/foo2.ipdlh",
            )
        ]
        ipdlsrcs = [
            f"{ipdl_root}/bar1.ipdl",
            f"{ipdl_root}/foo1.ipdl",
            *static_ipdlsrcs,
        ]

        self.maxDiff = None
        deps = (
            "backend.mk Makefile $(DEPTH)/config/autoconf.mk "
            "$(topsrcdir)/config/config.mk"
        )
        preprocess = [
            "$(RM) $@",
            "$(call py_action,preprocessor $@,$(DEFINES) $(ACDEFINES) $< -o $@)",
        ]
        expected = [
            f"bar1.ipdl: {topsrcdir}/bar/bar1.ipdl {deps}",
            *preprocess,
            f"foo1.ipdl: {topsrcdir}/foo/foo1.ipdl {deps}",
            *preprocess,
            f"ALL_IPDLSRCS := bar1.ipdl foo1.ipdl {' '.join(static_ipdlsrcs)}",
            "EXPORT_TARGETS += ipdl.track",
            "ipdl.track: $(ALL_IPDLSRCS) ipdlsrcs.txt"
            " $(srcdir)/sync-messages.ini $(srcdir)/message-metadata.ini"
            " $(topsrcdir)/ipdl/ipdl.py $(topsrcdir)/ipdl/ipdl/lower.py",
            "$(call BUILDSTATUS,START_Ipdl ipdl.py)",
            "$(PYTHON3) $(srcdir)/ipdl.py"
            " --sync-msg-list=$(srcdir)/sync-messages.ini"
            " --msg-metadata=$(srcdir)/message-metadata.ini"
            " --outheaders-dir=$(@D)/_ipdlheaders"
            " --outcpp-dir=$(@D)"
            f" -I{ipdl_root} -I{topsrcdir}/bar -I{topsrcdir}/foo"
            " --file-list ipdlsrcs.txt",
            "touch $@",
            "$(call BUILDSTATUS,END_Ipdl ipdl.py)",
        ]

        self.assertEqual(lines[2 : 2 + len(expected)], expected)

        with open(mozpath.join(env.topobjdir, "root.mk")) as fh:
            export_dirs = next(l for l in fh if l.startswith("export_dirs"))
        self.assertIn("ipdl", export_dirs.split())

        with open(mozpath.join(env.topobjdir, "backend.RecursiveMakeBackend.in")) as fh:
            inputs = fh.read().split()
        self.assertEqual(
            [
                i
                for i in inputs
                if i.startswith(f"{topsrcdir}/ipdl") and not i.endswith("moz.build")
            ],
            [
                f"{topsrcdir}/ipdl",
                f"{topsrcdir}/ipdl/ipdl",
                f"{topsrcdir}/ipdl/ipdl/cxx",
            ],
        )

        # Check the ipdlsrcs.txt file was written correctly.
        self.assertTrue(ipdlsrcs_file_path, "ipdlsrcs.txt was written")
        with open(ipdlsrcs_file_path) as f:
            ipdlsrcs_file_contents = f.read().splitlines()

        self.assertEqual(
            ipdlsrcs_file_contents,
            ipdlsrcs,
            "ipdlsrcs.txt contains all IPDL sources",
        )

        # Check that each directory declares the generated relevant .cpp files
        # to be built in CPPSRCS.
        # ENABLE_UNIFIED_BUILD defaults to False without mozilla-central's
        # moz.configure so we don't see unified sources here.
        for dir, expected in (
            (".", []),
            ("ipdl", []),
            (
                "bar",
                [
                    "CPPSRCS += "
                    + " ".join(
                        f"{ipdl_root}/{f}"
                        for f in [
                            "bar.cpp",
                            "bar1.cpp",
                            "bar1Child.cpp",
                            "bar1Parent.cpp",
                            "bar2.cpp",
                            "barChild.cpp",
                            "barParent.cpp",
                        ]
                    )
                ],
            ),
            (
                "foo",
                [
                    "CPPSRCS += "
                    + " ".join(
                        f"{ipdl_root}/{f}"
                        for f in [
                            "foo.cpp",
                            "foo1.cpp",
                            "foo1Child.cpp",
                            "foo1Parent.cpp",
                            "foo2.cpp",
                            "fooChild.cpp",
                            "fooParent.cpp",
                        ]
                    )
                ],
            ),
        ):
            backend_path = mozpath.join(env.topobjdir, dir, "backend.mk")
            lines = [l.strip() for l in open(backend_path).readlines()]

            found = [str for str in lines if str.startswith("CPPSRCS")]
            self.assertEqual(found, expected)

    def test_defines(self):
        """Test that DEFINES are written to backend.mk correctly."""
        env = self._consume("defines", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        var = "DEFINES"
        defines = [val for val in lines if val.startswith(var)]

        expected = ["DEFINES += -DFOO '-DBAZ=\"ab'\\''cd\"' -UQUX -DBAR=7 -DVALUE=xyz"]
        self.assertEqual(defines, expected)

    def test_local_includes(self):
        """Test that LOCAL_INCLUDES are written to backend.mk correctly."""
        env = self._consume("local_includes", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "LOCAL_INCLUDES += -I$(srcdir)/bar/baz",
            "LOCAL_INCLUDES += -I$(srcdir)/foo",
        ]

        found = [str for str in lines if str.startswith("LOCAL_INCLUDES")]
        self.assertEqual(found, expected)

    def test_objdir_local_includes(self):
        env = self._consume("objdir-local-includes", RecursiveMakeBackend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        lines = [l.strip() for l in open(root_deps_path).readlines()]
        self.assertIn("consumer/target-objects: producer/pre-compile", lines)
        self.assertEqual(
            lines.count("producer/target-objects: producer/pre-compile"), 1
        )
        self.assertEqual(
            [l for l in lines if l.startswith("srcdir-only/target-objects:")], []
        )

    def test_generated_includes(self):
        """Test that GENERATED_INCLUDES are written to backend.mk correctly."""
        env = self._consume("generated_includes", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            "LOCAL_INCLUDES += -I$(CURDIR)/bar/baz",
            "LOCAL_INCLUDES += -I$(CURDIR)/foo",
        ]

        found = [str for str in lines if str.startswith("LOCAL_INCLUDES")]
        self.assertEqual(found, expected)

    def test_generated_file_depends_on_rust_archive(self):
        """Test a generated file depending on a non-default Rust archive."""
        env = self._consume("generated-file-rust-archive-dep", RecursiveMakeBackend)

        root_deps = [
            l.strip()
            for l in open(mozpath.join(env.topobjdir, "root-deps.mk")).readlines()
        ]
        self.assertIn("consumer/pre-compile: rust/test-category", root_deps)

        backend_path = mozpath.join(env.topobjdir, "consumer/backend.mk")
        self.assertIn(
            "$(DEPTH)/x86_64-unknown-linux-gnu/release/librandom_crate.a",
            open(backend_path).read(),
        )

    def _cargo_deps(self, var, spec, *inputs, config=".cargo/config.toml"):
        return " ".join((
            f"{var} := {spec}",
            "$(topsrcdir)/python/mozbuild/mozbuild/rust_commands.py",
            "$(topsrcdir)/python/mozbuild/mozbuild/action/run_cargo.py",
            "$(topsrcdir)/Cargo.lock",
            config,
            *inputs,
        ))

    def test_rust_library(self):
        """Test that a Rust library is written to backend.mk correctly."""
        env = self._consume("rust-library", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            "RUST_LIBRARY_FILE := x86_64-unknown-linux-gnu/release/libtest_library.a",
            "CARGO_FILE := $(srcdir)/Cargo.toml",
            "CARGO_TARGET_DIR := %s" % env.topobjdir,
            self._cargo_deps("CARGO_LIBRARY_DEPS", ".cargo-library-spec.json"),
        ]

        self.assertEqual(lines, expected)

    def _cargo_config_rules(self, name):
        env = self._consume(name, RecursiveMakeBackend)
        with open(mozpath.join(env.topobjdir, "root-deps.mk")) as fh:
            return [l.rstrip() for l in fh if "config.toml" in l]

    def test_rust_cargo_config_order(self):
        self.assertEqual(
            self._cargo_config_rules("rust-library-cargo-config"),
            [
                "$(rust_targets): $(DEPTH)/.cargo/config.toml",
                "recurse_pre-export: $(DEPTH)/.cargo/config.toml",
            ],
        )

    def test_rust_cargo_config_order_undeclared(self):
        self.assertEqual(self._cargo_config_rules("rust-library"), [])

    def test_rust_cargo_config_order_subdir(self):
        self.assertEqual(self._cargo_config_rules("cargo-config-subdir"), [])

    def test_rust_library_with_cargo_profile(self):
        """Test that a Rust library's Cargo profile is written to backend.mk."""
        env = self._consume("rust-library-cargo-profile", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            "RUST_LIBRARY_FILE := "
            "x86_64-unknown-linux-gnu/release-custom/libprofile_library.a",
            "CARGO_FILE := $(srcdir)/Cargo.toml",
            f"CARGO_TARGET_DIR := {env.topobjdir}",
            self._cargo_deps("CARGO_LIBRARY_DEPS", ".cargo-library-spec.json"),
        ]

        self.assertEqual(lines, expected)

    def _cargo_spec(self, env, filename):
        with open(mozpath.join(env.topobjdir, filename)) as fh:
            return json.load(fh)

    def test_rust_library_command_spec(self):
        """The Cargo command spec is serialized next to the library."""
        env = self._consume("rust-library", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]

        self.assertEqual(edge["kind"], "library")
        self.assertEqual(edge["names"], ["libtest_library.a"])
        self.assertEqual(
            edge["outputs"], ["x86_64-unknown-linux-gnu/release/libtest_library.a"]
        )
        self.assertEqual(edge["cargo_profile_suffix"], "")
        self.assertEqual(edge["cargo_crate_type"], "")
        self.assertTrue(edge["manifest_path"].endswith("Cargo.toml"))
        self.assertEqual(edge["working_directory"], mozpath.normsep(env.topobjdir))
        self.assertIs(edge["lto"], True)

    def test_rust_library_no_lto_command_spec(self):
        """The LTO opt out reaches the Cargo command spec."""
        env = self._consume("rust-library-no-lto", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]
        self.assertIs(edge["lto"], False)

    def test_rust_command_spec_carries_configuration(self):
        """The spec is the action's only input, so it holds the configuration."""
        from mozbuild.rust_commands import CARGO_CONFIG_KEYS

        env = self._consume("rust-library", RecursiveMakeBackend)

        spec = self._cargo_spec(env, ".cargo-library-spec.json")

        self.assertEqual(spec["topsrcdir"], env.topsrcdir)
        self.assertEqual(spec["topobjdir"], env.topobjdir)
        self.assertEqual(
            spec["config"],
            {k: env.substs[k] for k in CARGO_CONFIG_KEYS if k in env.substs},
        )
        self.assertIn("RUST_TARGET", spec["config"])
        self.assertNotIn("LIB_SUFFIX", spec["config"])

    def test_rust_megazord_library_command_spec(self):
        """A library's Cargo profile and crate type reach its Cargo spec."""
        env = self._consume("rust-megazord-library", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]

        self.assertEqual(edge["kind"], "library")
        self.assertEqual(edge["cargo_profile_suffix"], "megazord")
        self.assertEqual(edge["cargo_crate_type"], "staticlib")

    def test_rust_megazord_tests_command_spec(self):
        """A test colocated with a library uses that library's Cargo profile."""
        env = self._consume("rust-megazord-library", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-tests-spec.json")["edge"]

        self.assertEqual(edge["kind"], "test")
        self.assertEqual(edge["cargo_profile_suffix"], "megazord")
        self.assertEqual(edge["cargo_crate_type"], "")
        self.assertEqual(edge["rustflags"], [])

    def test_rust_tests_command_spec(self):
        """An ordinary test edge carries its package names and no Cargo profile."""
        env = self._consume("rust-library-flags", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-tests-spec.json")["edge"]
        self.assertEqual(edge["kind"], "test")
        self.assertEqual(edge["names"], ["flags-tests"])
        self.assertEqual(edge["cargo_profile_suffix"], "")
        dist_bin = mozpath.join(env.topobjdir, "dist", "bin")
        self.assertEqual(edge["rustflags"], ["-C", f"link-arg=-Wl,-rpath,{dist_bin}"])

    def test_rust_tests_command_spec_clang_cl(self):
        env = self._get_environment(
            "rust-library-flags", substs={"OS_TARGET": "WINNT", "CC_TYPE": "clang-cl"}
        )
        env = self._consume("rust-library-flags", RecursiveMakeBackend, env=env)
        edge = self._cargo_spec(env, ".cargo-tests-spec.json")["edge"]
        self.assertEqual(edge["rustflags"], ["-C", "link-arg=-FORCE:UNRESOLVED"])

    def test_rust_tests_command_spec_mingw(self):
        env = self._get_environment(
            "rust-library-flags", substs={"OS_TARGET": "WINNT", "CC_TYPE": "clang"}
        )
        env = self._consume("rust-library-flags", RecursiveMakeBackend, env=env)
        edge = self._cargo_spec(env, ".cargo-tests-spec.json")["edge"]
        self.assertEqual(
            edge["rustflags"], ["-C", "link-arg=-Wl,-Xlink=-force:unresolved"]
        )

    def test_rust_tests_index(self):
        env = self._consume("rust-library-flags", RecursiveMakeBackend)
        self.assertEqual(
            self._cargo_spec(env, "rust-tests.json"),
            {"crates": ["flags-tests"]},
        )

    def test_check_tests_index(self):
        env = self._consume("legacy-run-tests", RecursiveMakeBackend)
        srcdir = mozpath.normsep(env.topsrcdir)
        objdir = mozpath.normsep(env.topobjdir)
        self.assertEqual(
            self._cargo_spec(env, "check-tests.json"),
            {
                "rust": [],
                "tests": [
                    {
                        "argv": [
                            f"{objdir}/python3",
                            f"{srcdir}/check.py",
                            "--strict",
                            f"{objdir}/dist/bin/prog",
                        ],
                        "cwd": objdir,
                        "depends": [f"{srcdir}/check.py"],
                        "description": "the check script",
                        "env": {"FOO": "1"},
                    },
                    {
                        "argv": [f"{objdir}/dist/bin/prog"],
                        "cwd": objdir,
                        "depends": [],
                        "description": None,
                        "env": {},
                    },
                ],
            },
        )

    def test_check_tests_index_rust_tests(self):
        env = self._get_environment(
            "rust-library-flags", substs={"MOZ_RUST_TESTS": "1"}
        )
        env = self._consume("rust-library-flags", RecursiveMakeBackend, env=env)
        self.assertEqual(
            self._cargo_spec(env, "check-tests.json"),
            {
                "rust": [f"{mozpath.normsep(env.topobjdir)}/.cargo-tests-spec.json"],
                "tests": [],
            },
        )

    def test_check_tests_index_without_rust_tests(self):
        env = self._consume("rust-library-flags", RecursiveMakeBackend)
        self.assertEqual(
            self._cargo_spec(env, "check-tests.json"), {"rust": [], "tests": []}
        )

    def test_rust_library_command_spec_computed_flags(self):
        """A directory's computed compile and link flags reach the spec."""
        env = self._consume("rust-library-flags", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]

        self.assertIn("-DMOZ_RUST_SPEC_CFLAG", edge["computed_cflags"])
        self.assertIn("-DMOZ_RUST_SPEC_CFLAG", edge["computed_cxxflags"])
        self.assertIn("-DMOZ_RUST_SPEC_HOST_CFLAG", edge["computed_host_cflags"])
        self.assertIn("-DMOZ_RUST_SPEC_HOST_CFLAG", edge["computed_host_cxxflags"])
        self.assertIn("-Wl,--moz-rust-spec-ldflag", edge["link_flags"])

    def _assert_rust_library_spec_flags(self, substs):
        env = self._get_environment("rust-library-flags", substs=substs)
        self._consume("rust-library-flags", RecursiveMakeBackend, env=env)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]

        cflags = [
            "-DMOZ_RUST_SPEC_CFLAG",
            f"-I{env.topsrcdir}",
            f"-I{env.topobjdir}",
            f"-I{mozpath.join(env.topobjdir, 'dist', 'include')}",
            "-fno-strict-aliasing",
            "-ffp-contract=off",
        ]
        self.assertEqual(edge["computed_cflags"], cflags)
        self.assertEqual(edge["computed_cxxflags"], cflags)
        self.assertEqual(edge["link_flags"], ["-Wl,--moz-rust-spec-ldflag"])

    def test_rust_library_command_spec_computed_flags_nspr(self):
        env = self._get_environment(
            "rust-library-flags", substs={"NSPR_CFLAGS": ["-I/obj/nspr"]}
        )
        self._consume("rust-library-flags", RecursiveMakeBackend, env=env)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]

        self.assertIn("-DMOZ_RUST_SPEC_HOST_CFLAG", edge["computed_host_cflags"])
        self.assertNotIn("-I/obj/nspr", edge["computed_host_cflags"])
        self.assertNotIn("-I/obj/nspr", edge["computed_host_cxxflags"])

    def test_rust_library_command_spec_computed_flags_host_cppflags(self):
        env = self._get_environment(
            "rust-library-flags", substs={"HOST_CPPFLAGS": ["-DHOSTPP"]}
        )
        self._consume("rust-library-flags", RecursiveMakeBackend, env=env)

        edge = self._cargo_spec(env, ".cargo-library-spec.json")["edge"]

        self.assertIn("-DMOZ_RUST_SPEC_HOST_CFLAG", edge["computed_host_cflags"])
        self.assertNotIn("-DHOSTPP", edge["computed_host_cflags"])
        self.assertNotIn("-DHOSTPP", edge["computed_host_cxxflags"])

    def test_rust_library_command_spec_computed_flags_lto(self):
        self._assert_rust_library_spec_flags({
            "MOZ_LTO_CFLAGS": ["-flto=thin"],
            "MOZ_LTO_LDFLAGS": ["-flto=thin"],
        })

    def test_rust_library_command_spec_computed_flags_pgo(self):
        self._assert_rust_library_spec_flags({
            "MOZ_PROFILE_GENERATE": "1",
            "PROFILE_GEN_CFLAGS": ["-fprofile-generate"],
            "PROFILE_GEN_LDFLAGS": ["-fprofile-generate"],
        })

    def test_computed_pgo_cflags(self):
        env = self._get_environment(
            "rust-library-flags",
            substs={
                "MOZ_PROFILE_GENERATE": "1",
                "PROFILE_GEN_CFLAGS": ["-fprofile-generate"],
            },
        )
        self._consume("rust-library-flags", RecursiveMakeBackend, env=env)

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            lines = [l.strip() for l in fh if l.startswith("COMPUTED_PGO_CFLAGS")]
        self.assertEqual(lines, ["COMPUTED_PGO_CFLAGS += -fprofile-generate"])

    def test_host_rust_library(self):
        """Test that a Rust library is written to backend.mk correctly."""
        env = self._consume("host-rust-library", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            "HOST_RUST_LIBRARY_FILE := x86_64-unknown-linux-gnu/release/libhostrusttool.a",
            "CARGO_FILE := $(srcdir)/Cargo.toml",
            "CARGO_TARGET_DIR := %s" % env.topobjdir,
            self._cargo_deps(
                "CARGO_HOST_LIBRARY_DEPS", ".cargo-host-library-spec.json"
            ),
        ]

        self.assertEqual(lines, expected)

    def test_host_rust_library_command_spec(self):
        """A host library edge is classified as host in its Cargo spec."""
        env = self._consume("host-rust-library", RecursiveMakeBackend)

        edge = self._cargo_spec(env, ".cargo-host-library-spec.json")["edge"]
        self.assertEqual(edge["kind"], "host-library")
        self.assertEqual(edge["names"], ["libhostrusttool.a"])

    def test_host_rust_library_with_features(self):
        """Test that a host Rust library with features is written to backend.mk correctly."""
        env = self._consume("host-rust-library-features", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            "HOST_RUST_LIBRARY_FILE := x86_64-unknown-linux-gnu/release/libhostrusttool.a",
            "CARGO_FILE := $(srcdir)/Cargo.toml",
            "CARGO_TARGET_DIR := %s" % env.topobjdir,
            self._cargo_deps(
                "CARGO_HOST_LIBRARY_DEPS", ".cargo-host-library-spec.json"
            ),
        ]

        self.assertEqual(lines, expected)

    def test_rust_library_with_features(self):
        """Test that a Rust library with features is written to backend.mk correctly."""
        env = self._consume("rust-library-features", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            "RUST_LIBRARY_FILE := x86_64-unknown-linux-gnu/release/libfeature_library.a",
            "CARGO_FILE := $(srcdir)/Cargo.toml",
            "CARGO_TARGET_DIR := %s" % env.topobjdir,
            self._cargo_deps("CARGO_LIBRARY_DEPS", ".cargo-library-spec.json"),
        ]

        self.assertEqual(lines, expected)

    def test_rust_program_with_features(self):
        """Test that a Rust program with features is written to backend.mk correctly."""
        env = self._consume("rust-program-features", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            f"CARGO_FILE := {env.topsrcdir}/Cargo.toml",
            f"CARGO_TARGET_DIR := {env.topobjdir}",
            "RUST_PROGRAMS += $(DEPTH)/i686-pc-windows-msvc/release/test-program-features.exe",
            "RUST_CARGO_PROGRAMS += test-program-features",
            "RUST_PROGRAMS_EXECUTABLES += $(DEPTH)/i686-pc-windows-msvc/release/test-program-features.exe",
            "RUST_PROGRAMS_DEST := $(DEPTH)/dist/bin",
            "RUST_PROGRAMS_TARGET := target",
            "INSTALL_TARGETS += RUST_PROGRAMS",
            self._cargo_deps("CARGO_PROGRAM_DEPS", ".cargo-program-spec.json"),
        ]

        self.assertEqual(lines, expected)

    def test_rust_program_use_libs(self):
        env = self._consume("rust-program-use-libs", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "code", "backend.mk")) as fh:
            lines = [l.strip() for l in fh if l.startswith("CARGO_PROGRAM_DEPS")]
        self.assertEqual(
            lines,
            [
                self._cargo_deps(
                    "CARGO_PROGRAM_DEPS",
                    ".cargo-program-spec.json",
                    "../lib/foo.lib",
                    config="../.cargo/config.toml",
                )
            ],
        )

    def test_rust_library_use_libs(self):
        env = self._consume("rust-program-use-libs", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "rustlib", "backend.mk")) as fh:
            lines = [l.strip() for l in fh if l.startswith("CARGO_LIBRARY_DEPS")]
        self.assertEqual(
            lines,
            [
                self._cargo_deps(
                    "CARGO_LIBRARY_DEPS",
                    ".cargo-library-spec.json",
                    "../lib/foo.lib",
                    config="../.cargo/config.toml",
                )
            ],
        )

    def test_host_rust_program_with_features(self):
        """Test that a host Rust program with features is written to backend.mk correctly."""
        env = self._consume("host-rust-program-features", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            f"CARGO_FILE := {env.topsrcdir}/Cargo.toml",
            f"CARGO_TARGET_DIR := {env.topobjdir}",
            "HOST_RUST_PROGRAMS += $(DEPTH)/i686-pc-windows-msvc/release/test-host-program-features.exe",
            "HOST_RUST_CARGO_PROGRAMS += test-host-program-features",
            "HOST_RUST_PROGRAMS_EXECUTABLES += $(DEPTH)/i686-pc-windows-msvc/release/test-host-program-features.exe",
            "HOST_RUST_PROGRAMS_DEST := $(DEPTH)/dist/host/bin",
            "HOST_RUST_PROGRAMS_TARGET := host",
            "INSTALL_TARGETS += HOST_RUST_PROGRAMS",
            self._cargo_deps(
                "CARGO_HOST_PROGRAM_DEPS", ".cargo-host-program-spec.json"
            ),
        ]

        self.assertEqual(lines, expected)

    def test_rust_programs(self):
        """Test that `{HOST_,}RUST_PROGRAMS` are written to backend.mk correctly."""
        env = self._consume("rust-programs", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "code/backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            # Strip out computed flags, they're a PITA to test.
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            "CARGO_FILE := %s/code/Cargo.toml" % env.topsrcdir,
            "CARGO_TARGET_DIR := %s" % env.topobjdir,
            "RUST_PROGRAMS += $(DEPTH)/i686-pc-windows-msvc/release/target.exe",
            "RUST_CARGO_PROGRAMS += target",
            "RUST_PROGRAMS_EXECUTABLES += $(DEPTH)/i686-pc-windows-msvc/release/target.exe",
            "RUST_PROGRAMS_DEST := $(DEPTH)/dist/bin",
            "RUST_PROGRAMS_TARGET := target",
            "INSTALL_TARGETS += RUST_PROGRAMS",
            "module.rc: $(topsrcdir)/config/create_rc.py",
            "$(call BUILDSTATUS,START_Rc $@)",
            "$(PYTHON3) $(topsrcdir)/config/create_rc.py '' --include '' "
            "--dep-file '$(MDDEPDIR)/$@.d'",
            "$(call BUILDSTATUS,END_Rc $@)",
            "-include $(MDDEPDIR)/module.rc.d",
            "module.res: module.rc $(topsrcdir)/config/create_res.py",
            *self.RES_RECIPE,
            "HOST_RUST_PROGRAMS += $(DEPTH)/i686-pc-windows-msvc/release/host.exe",
            "HOST_RUST_CARGO_PROGRAMS += host",
            "HOST_RUST_PROGRAMS_EXECUTABLES += $(DEPTH)/i686-pc-windows-msvc/release/host.exe",
            "HOST_RUST_PROGRAMS_DEST := $(DEPTH)/dist/host/bin",
            "HOST_RUST_PROGRAMS_TARGET := host",
            "INSTALL_TARGETS += HOST_RUST_PROGRAMS",
            self._cargo_deps(
                "CARGO_PROGRAM_DEPS",
                ".cargo-program-spec.json",
                "module.res",
                config="../.cargo/config.toml",
            ),
            self._cargo_deps(
                "CARGO_HOST_PROGRAM_DEPS",
                ".cargo-host-program-spec.json",
                config="../.cargo/config.toml",
            ),
        ]

        self.assertEqual(lines, expected)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        lines = [l.strip() for l in open(root_deps_path).readlines()]

        self.assertTrue(
            any(l == "recurse_compile: code/host code/target" for l in lines)
        )

        root_path = mozpath.join(env.topobjdir, "root.mk")
        with open(root_path) as fh:
            syms_line = next(
                (l for l in fh.read().splitlines() if l.startswith("syms_targets :=")),
                "",
            )
        self.assertIn("code/syms", syms_line)

    def test_rust_program_command_specs(self):
        """Target and host program edges group every program of one kind."""
        env = self._consume("rust-programs", RecursiveMakeBackend)

        target = self._cargo_spec(env, "code/.cargo-program-spec.json")["edge"]
        self.assertEqual(target["kind"], "program")
        self.assertEqual(target["names"], ["target"])
        self.assertEqual(target["outputs"], ["i686-pc-windows-msvc/release/target.exe"])
        code = mozpath.normsep(mozpath.join(env.topobjdir, "code"))
        self.assertEqual(target["rustc_flags"], ["-C", f"link-arg={code}/module.res"])
        self.assertEqual(target["inputs"], [".cargo/config.toml", "code/module.res"])

        host = self._cargo_spec(env, "code/.cargo-host-program-spec.json")["edge"]
        self.assertEqual(host["kind"], "host-program")
        self.assertEqual(host["names"], ["host"])
        self.assertEqual(host["outputs"], ["i686-pc-windows-msvc/release/host.exe"])
        self.assertEqual(host["rustc_flags"], [])
        self.assertEqual(host["inputs"], [".cargo/config.toml"])

    def test_host_rust_program_output_category(self):
        """Test that a host Rust program with output_category is written correctly."""
        env = self._consume("host-rust-program-output-category", RecursiveMakeBackend)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [
            l.strip()
            for l in open(backend_path).readlines()[2:]
            if not l.startswith("COMPUTED_")
        ]

        expected = [
            f"CARGO_FILE := {env.topsrcdir}/Cargo.toml",
            f"CARGO_TARGET_DIR := {env.topobjdir}",
            "HOST_RUST_PROGRAMS += $(DEPTH)/i686-pc-windows-msvc/release/test-host-program-output-category.exe",
            "HOST_RUST_CARGO_PROGRAMS += test-host-program-output-category",
            "HOST_RUST_PROGRAMS_EXECUTABLES += $(DEPTH)/i686-pc-windows-msvc/release/test-host-program-output-category.exe",
            "HOST_RUST_PROGRAMS_DEST := $(DEPTH)/dist/host/bin",
            "HOST_RUST_PROGRAMS_TARGET := test-category",
            "INSTALL_TARGETS += HOST_RUST_PROGRAMS",
            "test-category:: $(DEPTH)/i686-pc-windows-msvc/release/test-host-program-output-category.exe",
            "MOZBUILD_NON_DEFAULT_TARGETS += $(DEPTH)/i686-pc-windows-msvc/release/test-host-program-output-category.exe",
            self._cargo_deps(
                "CARGO_HOST_PROGRAM_DEPS", ".cargo-host-program-spec.json"
            ),
        ]

        self.assertEqual(lines, expected)

    def test_rust_program_output_category(self):
        """A Rust program with output_category is excluded from syms_targets."""
        env = self._consume("rust-program-output-category", RecursiveMakeBackend)

        root_path = mozpath.join(env.topobjdir, "root.mk")
        with open(root_path) as fh:
            content = fh.read()

        syms_line = next(
            (l for l in content.splitlines() if l.startswith("syms_targets :=")),
            "",
        )

        self.assertIn("without-output-category/syms", syms_line)
        self.assertNotIn("with-output-category/syms", syms_line)

        self.assertIn("mixed/syms", syms_line)
        backend_path = mozpath.join(env.topobjdir, "mixed/backend.mk")
        with open(backend_path) as fh:
            lines = [l.strip() for l in fh.readlines()]
        rust_program = "$(DEPTH)/i686-pc-windows-msvc/release/mixed-rust.exe"
        self.assertIn(f"RUST_PROGRAMS += {rust_program}", lines)
        self.assertIn(f"MOZBUILD_NON_DEFAULT_TARGETS += {rust_program}", lines)

    def test_final_target(self):
        """Test that FINAL_TARGET is written to backend.mk correctly."""
        env = self._consume("final_target", RecursiveMakeBackend)

        expected = dict()
        expected[env.topobjdir] = []
        expected[mozpath.join(env.topobjdir, "both")] = [
            "DIST_SUBDIR = asubdir",
            "FINAL_TARGET = $(DEPTH)/dist/xpi-stage/mycrazyxpi/asubdir",
        ]
        expected[mozpath.join(env.topobjdir, "dist-subdir")] = [
            "DIST_SUBDIR = asubdir",
            "FINAL_TARGET = $(DEPTH)/dist/bin/asubdir",
        ]
        expected[mozpath.join(env.topobjdir, "xpi-name")] = [
            "FINAL_TARGET = $(DEPTH)/dist/xpi-stage/mycrazyxpi",
        ]
        expected[mozpath.join(env.topobjdir, "final-target")] = [
            "FINAL_TARGET = $(DEPTH)/random-final-target"
        ]
        for key, expected_rules in expected.items():
            backend_path = mozpath.join(key, "backend.mk")
            lines = [l.strip() for l in open(backend_path).readlines()[2:]]
            found = [
                str
                for str in lines
                if str.startswith("FINAL_TARGET")
                or str.startswith("XPI_NAME")
                or str.startswith("DIST_SUBDIR")
            ]
            self.assertEqual(found, expected_rules)

    def test_final_target_pp_files(self):
        """Test that FINAL_TARGET_PP_FILES is written to backend.mk correctly."""
        env, reg = self._dist_bin_registry("dist-files")
        entries = dict(reg)

        self.assertIn("install.rdf", entries)
        self.assertIn("main.js", entries)
        self.assertEqual(type(entries["install.rdf"]).__name__, "PreprocessedFile")

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        self.assertEqual([l for l in lines if "DIST_FILES" in l], [])

    def _dist_bin_registry(self, name, manifest="dist_bin"):
        env = self._consume(name, RecursiveMakeBackend)

        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "install", manifest)
        )
        reg = FileRegistry()
        m.populate_registry(reg)
        return env, reg

    def _install_dist_bin_rule(self, name):
        env = self._consume(name, RecursiveMakeBackend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        rule = [
            l
            for l in open(root_deps_path).readlines()
            if l.startswith("install-dist/bin:")
        ]

        self.assertEqual(len(rule), 1)
        return rule[0]

    def test_pp_defines(self):
        env, reg = self._dist_bin_registry("pp-defines")

        defines = reg["script.js"].defines
        self.assertEqual(defines["AB_CD"], env.substs["MOZ_UI_LOCALE"])
        self.assertEqual(defines["FROM_THE_DECLARATION"], "declared")
        self.assertEqual(defines["A_CONFIGURED_STRING"], "a value")

    def test_pp_defines_digit(self):
        _, reg = self._dist_bin_registry("pp-defines")

        self.assertEqual(reg["script.js"].defines["A_CONFIGURED_NUMBER"], 1)

    def test_pp_defines_boolean(self):
        _, reg = self._dist_bin_registry("pp-defines")

        defines = reg["script.js"].defines
        self.assertEqual(defines["DECLARED_ON"], 1)
        self.assertNotIn("DECLARED_OFF", defines)

    def test_pp_depfile(self):
        env, reg = self._dist_bin_registry("pp-defines")

        depfile = mozpath.normsep(reg["script.js"].depfile)
        self.assertTrue(depfile.endswith("/.deps/dist/bin/script.js.pp"), depfile)
        self.assertTrue(depfile.startswith(mozpath.normsep(env.topobjdir)), depfile)

    def test_pp_css_marker(self):
        _, reg = self._dist_bin_registry("pp-defines")

        self.assertEqual(reg["sheet.css"].marker, "%")
        self.assertEqual(reg["script.js"].marker, "#")

    def test_pp_no_make_rule(self):
        env = self._consume("pp-defines", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            body = fh.read()

        self.assertNotIn("PP_TARGETS", body)

    def test_final_target_files_absolute(self):
        """Absolute FINAL_TARGET_FILES are installed, and libraries checked."""
        env = self._get_environment("final-target-files-absolute")

        # The files only need to exist for the moz.build to be read, and *.pdb
        # is ignored tree-wide, so create them in the objdir rather than
        # checking them in.
        so = mozpath.join(env.topobjdir, "libfoo.so")
        pdb = mozpath.join(env.topobjdir, "libfoo.pdb")
        for path in (so, pdb):
            open(path, "a").close()

        self._consume("final-target-files-absolute", RecursiveMakeBackend, env=env)

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        lines = [l.strip() for l in open(backend_path).readlines()[2:]]

        expected = [
            # Debug information is installed, but there is nothing to check.
            f"$(INSTALL) {pdb} $(DEPTH)/dist/bin/",
            f"$(INSTALL) {so} $(DEPTH)/dist/bin/",
            "$(call py_action,check_binary libfoo.so,--prebuilt "
            "$(DEPTH)/dist/bin/libfoo.so)",
        ]

        found = [str for str in lines if "libfoo." in str]
        self.assertEqual(found, expected)

    def test_final_target_files_absolute_invalid(self):
        env = self._get_environment("final-target-files-absolute-invalid")
        with open(mozpath.join(env.topobjdir, "foo.txt"), "a"):
            pass

        with self.assertRaisesRegex(Exception, "must only be shared libraries"):
            self._consume(
                "final-target-files-absolute-invalid", RecursiveMakeBackend, env=env
            )

    def test_final_target_files_directory_wildcard(self):
        _, reg = self._dist_bin_registry("final-target-files-directory-wildcard")

        self.assertEqual(
            sorted(reg.paths()),
            ["foo/a/config.json", "foo/a/x.js", "foo/b/config.json", "foo/b/y.js"],
        )

    def test_final_target_files_renamed_wildcard(self):
        _, reg = self._dist_bin_registry("final-target-files-renamed-wildcard")

        self.assertEqual(sorted(reg.paths()), ["foo/icons/a.svg", "foo/icons/b.svg"])

    def test_chrome_manifest_resource(self):
        _, reg = self._dist_bin_registry("chrome-manifest-resource")
        body = reg["chrome/browser.manifest"].open().read().decode("utf-8")

        self.assertEqual(
            body.splitlines(),
            [
                "content testcontent browser/testcontent/",
                "resource testres browser/testres/ contentaccessible=yes",
            ],
        )

    def test_chrome_manifest_installed(self):
        env, reg = self._dist_bin_registry("chrome-manifest-resource")

        self.assertIn("chrome/browser.manifest", reg.paths())
        self.assertIn("chrome.manifest", reg.paths())
        top = reg["chrome.manifest"].open().read().decode("utf-8")
        self.assertEqual(top.splitlines(), ["manifest chrome/browser.manifest"])

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            self.assertNotIn("buildlist", fh.read())

    def test_pp_files_extra_deps_not_generated(self):
        with self.assertRaisesRegex(Exception, "top level backend file"):
            self._consume("pp-files-extra-deps", RecursiveMakeBackend)

    def test_pp_files_extra_deps_post_process(self):
        """PP_FILES_EXTRA_DEPS pointing at a generated file in another
        directory adds a cross-directory build-order dependency."""
        # The install runs from the top level Makefile, so the generated file it
        # reads is a prerequisite of the install rather than of the directory
        # that uses it.
        rule = self._install_dist_bin_rule("pp-files-extra-deps-generated")

        self.assertIn("$(DEPTH)/generated-header.h", rule)

    def test_pp_files_extra_deps_other_directory(self):
        rule = self._install_dist_bin_rule("pp-files-extra-deps-other-directory")

        self.assertIn("$(DEPTH)/producer/generated-header.h", rule)

    def _dist_bin_manifest(self, srcdir):
        env = self._consume(srcdir, RecursiveMakeBackend)

        return env, InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "install", "dist_bin")
        )

    def test_localized_files(self):
        """A localized install is described the same way as any other, so its
        destinations are part of what the install recorded.
        """
        env, m = self._dist_bin_manifest("localized-files")

        reg = FileRegistry()
        m.populate_registry(reg)
        self.assertEqual(sorted(reg.paths()), ["bar.ini", "foo.js"])

        # A pattern is expanded by the install, so it is recorded as one
        # rather than as the files it happens to match now.
        patterns = [e for e in m._dests.values() if e[0] == m.PATTERN_LINK]
        self.assertEqual(len(patterns), 1)
        self.assertEqual(patterns[0][2], "*.abc")

        backend_path = mozpath.join(env.topobjdir, "backend.mk")
        body = open(backend_path).read()
        self.assertNotIn("LOCALIZED_FILES", body)

    def test_a_localized_install_reads_the_source_locale(self):
        """A build installs the source locale, en-US, whatever locale it is
        configured for. Any other locale is staged from the merge tree by the
        locale staging action.
        """
        env = self._get_environment("localized-files", substs={"MOZ_UI_LOCALE": "fr"})
        self._consume("localized-files", RecursiveMakeBackend, env=env)
        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "install", "dist_bin")
        )
        reg = FileRegistry()
        m.populate_registry(reg)

        for dest in ("bar.ini", "foo.js"):
            path = mozpath.normsep(reg[dest].path)
            self.assertTrue(path.endswith(f"/en-US/{dest}"), path)

    def test_localized_pp_files(self):
        """A localized preprocessed install carries what it is preprocessed
        with, and a localization is allowed to hold no directive at all.
        """
        env, m = self._dist_bin_manifest("localized-pp-files")

        reg = FileRegistry()
        m.populate_registry(reg)
        self.assertEqual(sorted(reg.paths()), ["bar.ini", "foo.js"])
        for dest in ("bar.ini", "foo.js"):
            entry = reg[dest]
            self.assertEqual(type(entry).__name__, "PreprocessedFile")
            self.assertTrue(entry.silence_missing_directive_warnings)
            self.assertEqual(entry.defines["AB_CD"], env.substs["MOZ_UI_LOCALE"])

        body = open(mozpath.join(env.topobjdir, "backend.mk")).read()
        self.assertNotIn("LOCALIZED_PP_FILES", body)

    def test_config(self):
        """Test that CONFIGURE_SUBST_FILES are properly handled."""
        env = self._consume("test_config", RecursiveMakeBackend)

        self.assertEqual(
            open(os.path.join(env.topobjdir, "file")).readlines(),
            ["#ifdef foo\n", "bar baz\n", "@bar@\n"],
        )

    def test_prog_lib_c_only(self):
        """Test that C-only binary artifacts are marked as such."""
        env = self._consume("prog-lib-c-only", RecursiveMakeBackend)

        # PROGRAM C-onlyness.
        with open(os.path.join(env.topobjdir, "c-program", "backend.mk")) as fh:
            lines = fh.readlines()
            lines = [line.rstrip() for line in lines]

            self.assertIn("PROG_IS_C_ONLY_c_test_program := 1", lines)

        with open(os.path.join(env.topobjdir, "cxx-program", "backend.mk")) as fh:
            lines = fh.readlines()
            lines = [line.rstrip() for line in lines]

            # Test for only the absence of the variable, not the precise
            # form of the variable assignment.
            for line in lines:
                self.assertNotIn("PROG_IS_C_ONLY_cxx_test_program", line)

        # SIMPLE_PROGRAMS C-onlyness.
        with open(os.path.join(env.topobjdir, "c-simple-programs", "backend.mk")) as fh:
            lines = fh.readlines()
            lines = [line.rstrip() for line in lines]

            self.assertIn("PROG_IS_C_ONLY_c_simple_program := 1", lines)

        with open(
            os.path.join(env.topobjdir, "cxx-simple-programs", "backend.mk")
        ) as fh:
            lines = fh.readlines()
            lines = [line.rstrip() for line in lines]

            for line in lines:
                self.assertNotIn("PROG_IS_C_ONLY_cxx_simple_program", line)

        # Libraries C-onlyness.
        with open(os.path.join(env.topobjdir, "c-library", "backend.mk")) as fh:
            lines = fh.readlines()
            lines = [line.rstrip() for line in lines]

            self.assertIn("LIB_IS_C_ONLY := 1", lines)

        with open(os.path.join(env.topobjdir, "cxx-library", "backend.mk")) as fh:
            lines = fh.readlines()
            lines = [line.rstrip() for line in lines]

            for line in lines:
                self.assertNotIn("LIB_IS_C_ONLY", line)

    def test_prog_c_only_bin_suffix(self):
        env = self._get_environment("prog-lib-c-only", substs={"BIN_SUFFIX": ".exe"})
        self._consume("prog-lib-c-only", RecursiveMakeBackend, env=env)

        for subdir in ("c-program", "c-simple-programs"):
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                lines = [line.rstrip() for line in fh if "PROG_IS_C_ONLY" in line]
            self.assertEqual(lines, [])

    def _cpp_unit_tests_lines(self, substs=None):
        env = self._get_environment("cpp-unit-tests", substs=substs)
        self._consume("cpp-unit-tests", RecursiveMakeBackend, env=env)

        with open(os.path.join(env.topobjdir, "backend.mk")) as fh:
            return [
                l.rstrip()
                for l in fh
                if l.startswith((
                    "SIMPLE_PROGRAMS",
                    "CPP_UNIT_TESTS",
                    "INSTALL_TARGETS",
                ))
            ]

    def test_cpp_unit_tests(self):
        self.assertEqual(
            self._cpp_unit_tests_lines(),
            [
                "SIMPLE_PROGRAMS += TestOne",
                "INSTALL_TARGETS += PROGRAMS",
                "CPP_UNIT_TESTS += TestOne",
                "CPP_UNIT_TESTS_FILES += TestOne",
                "CPP_UNIT_TESTS_DEST := $(DEPTH)/dist/cppunittests",
                "CPP_UNIT_TESTS_TARGET := target",
                "INSTALL_TARGETS += CPP_UNIT_TESTS",
                "SIMPLE_PROGRAMS += TestTwo",
                "CPP_UNIT_TESTS += TestTwo",
                "CPP_UNIT_TESTS_FILES += TestTwo",
            ],
        )

    def test_cpp_unit_tests_profile_generate(self):
        self.assertEqual(self._cpp_unit_tests_lines({"MOZ_PROFILE_GENERATE": "1"}), [])

    def _simple_programs_backend_mk(self, **substs):
        env = self._get_environment("program-paths", substs=substs)
        self._consume("program-paths", RecursiveMakeBackend, env=env)
        with open(os.path.join(env.topobjdir, "dist-bin-simple", "backend.mk")) as fh:
            return fh.read()

    def test_simple_programs_install(self):
        env = self._consume("program-paths", RecursiveMakeBackend)

        def install_lines(subdir):
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                return [
                    l
                    for l in fh.read().splitlines()
                    if l.startswith(("PROGRAMS_", "INSTALL_TARGETS"))
                ]

        self.assertEqual(
            install_lines("dist-bin-simple"),
            [
                "PROGRAMS_EXECUTABLES += simple.prog",
                "PROGRAMS_DEST := $(DEPTH)/dist/bin",
                "PROGRAMS_TARGET := target",
                "INSTALL_TARGETS += PROGRAMS",
            ],
        )
        self.assertEqual(install_lines("not-installed-simple"), [])

    def test_simple_programs_profile_generate(self):
        self.assertIn("simple.prog_OBJS", self._simple_programs_backend_mk())
        profile_generate = self._simple_programs_backend_mk(MOZ_PROFILE_GENERATE="1")
        self.assertNotIn("SIMPLE_PROGRAMS", profile_generate)
        self.assertNotIn("simple.prog_OBJS", profile_generate)

    def test_simple_programs_install_profile_generate(self):
        def track_lines(**substs):
            backend_mk = self._simple_programs_backend_mk(**substs)
            return [l for l in backend_mk.splitlines() if ".track" in l]

        manifest = "$(topobjdir)/_build_manifests/built/dist-bin-simple/misc"
        self.assertEqual(
            track_lines(),
            [
                f"misc:: {manifest}.track",
                f"{manifest}.track: {manifest}",
                f"\t$(call py_action,process_install_manifest dist-bin-simple/misc,"
                f"--track {manifest}.track $(topobjdir) {manifest})",
                f"{manifest}.track: simple.prog",
            ],
        )
        self.assertEqual(track_lines(MOZ_PROFILE_GENERATE="1"), [])

    def test_simple_programs_bundle_profile_generate(self):
        def bundle_lines(**substs):
            backend_mk = self._simple_programs_backend_mk(**substs)
            return [l for l in backend_mk.splitlines() if "Simple.app" in l]

        spec = "dist_bin_Simple.app.bundle.json"
        self.assertEqual(
            bundle_lines(),
            [
                f"libs:: $(DEPTH)/dist/bin/simple.prog {spec}",
                f"\t$(call py_action,assemble_macos_bundle Simple.app,{spec})",
            ],
        )
        self.assertEqual(bundle_lines(MOZ_PROFILE_GENERATE="1"), [])

    def test_linkage(self):
        env = self._consume("linkage", RecursiveMakeBackend)
        expected_linkage = {
            "prog": {
                "SHARED_LIBS": ["$(DEPTH)/dist/bin/qux.so", "$(DEPTH)/dist/bin/baz.so"],
                "STATIC_LIBS": ["$(DEPTH)/real/foo.a"],
                "OS_LIBS": ["-lfoo", "-lbaz", "-lbar"],
            },
            "shared": {
                "OS_LIBS": ["-lfoo"],
                "SHARED_LIBS": ["$(DEPTH)/dist/bin/qux.so"],
                "STATIC_LIBS": [],
            },
            "static": {
                "STATIC_LIBS": ["$(DEPTH)/real/foo.a"],
                "OS_LIBS": ["-lbar"],
                "SHARED_LIBS": ["$(DEPTH)/dist/bin/qux.so"],
            },
            "real": {
                "STATIC_LIBS": [],
                "SHARED_LIBS": ["$(DEPTH)/dist/bin/qux.so"],
                "OS_LIBS": ["-lbaz"],
            },
        }
        actual_linkage = {}
        for name in expected_linkage.keys():
            with open(os.path.join(env.topobjdir, name, "backend.mk")) as fh:
                actual_linkage[name] = [line.rstrip() for line in fh.readlines()]
        for name in expected_linkage:
            for var in expected_linkage[name]:
                for val in expected_linkage[name][var]:
                    line = "%s += %s" % (var, val)
                    self.assertIn(line, actual_linkage[name])
                    actual_linkage[name].remove(line)
                for line in actual_linkage[name]:
                    self.assertNotIn("%s +=" % var, line)

    def test_list_files(self):
        env = self._consume("linkage", RecursiveMakeBackend)
        expected_list_files = {
            "prog/MyProgram_exe.list": [
                "../static/bar/bar1.o",
                "../static/bar/bar2.o",
                "../static/bar/bar_helper/bar_helper1.o",
                "../build-static-lib-archive/frob1.o",
            ],
            "shared/baz_so.list": ["baz/baz1.o"],
        }
        actual_list_files = {}
        for name in expected_list_files.keys():
            with open(os.path.join(env.topobjdir, name)) as fh:
                actual_list_files[name] = [line.rstrip() for line in fh.readlines()]
        for name in expected_list_files:
            self.assertEqual(
                actual_list_files[name],
                [os.path.normpath(f) for f in expected_list_files[name]],
            )

        # We don't produce a list file for a shared library composed only of
        # object files in its directory, but instead list them in a variable.
        with open(os.path.join(env.topobjdir, "prog", "qux", "backend.mk")) as fh:
            lines = [line.rstrip() for line in fh.readlines()]

        self.assertIn("qux.so_OBJS := qux1.o", lines)

    def test_build_static_lib_archive(self):
        """BUILD_STATIC_LIB_ARCHIVE builds an archive without changing linkage."""
        env = self._consume("linkage", RecursiveMakeBackend)

        with open(
            os.path.join(env.topobjdir, "build-static-lib-archive", "backend.mk")
        ) as fh:
            lines = [line.rstrip() for line in fh.readlines()]

        self.assertIn("LIBRARY := $(REAL_LIBRARY)", lines)
        self.assertIn("frob.a_OBJS := frob1.o", lines)
        self.assertIn("STATIC_LIB_FILES := $(REAL_LIBRARY)", lines)
        self.assertIn("STATIC_LIB_DEST := $(DEPTH)/dist/lib", lines)
        self.assertIn("STATIC_LIB_TARGET := target", lines)
        self.assertIn("INSTALL_TARGETS += STATIC_LIB", lines)

        # NO_EXPAND_LIBS implies BUILD_STATIC_LIB_ARCHIVE.
        with open(os.path.join(env.topobjdir, "real", "backend.mk")) as fh:
            lines = [line.rstrip() for line in fh.readlines()]

        self.assertIn("LIBRARY := $(REAL_LIBRARY)", lines)

    def test_rust_library_depends_on_archive(self):
        """A Rust library must depend on the archive of a BUILD_STATIC_LIB_ARCHIVE
        library it uses, so the archive exists before cargo runs."""
        env = self._consume("rust-library-archive-dep", RecursiveMakeBackend)

        root_deps_path = mozpath.join(env.topobjdir, "root-deps.mk")
        with open(root_deps_path) as fh:
            lines = [l.strip() for l in fh.readlines()]

        self.assertIn("rust/uniffi-target: archive/target middle/target-objects", lines)
        self.assertIn("archive/target: archive/target-objects", lines)

        backend_path = mozpath.join(env.topobjdir, "archive", "backend.mk")
        with open(backend_path) as fh:
            backend = [l.strip() for l in fh.readlines()]

        self.assertIn("LIBRARY := $(REAL_LIBRARY)", backend)
        self.assertIn("STATIC_LIB_DEST := $(DEPTH)/dist/lib", backend)
        # Without the target tier the install defaults to libs, which runs
        # after cargo has already looked for the archive in dist/lib.
        self.assertIn("STATIC_LIB_TARGET := target", backend)

    def _backend_mk_values(self, env, relobjdir, var):
        """The values of the `var += value` lines of relobjdir/backend.mk."""
        prefix = f"{var} += "
        with open(mozpath.join(env.topobjdir, relobjdir, "backend.mk")) as fh:
            return [l.strip()[len(prefix) :] for l in fh if l.startswith(prefix)]

    def test_rust_library_after_libm(self):
        """-lm goes between the C/C++ and the Rust static libraries, so
        compiler_builtins' weak libm functions don't override libm's. A
        linkable that doesn't link libm doesn't gain it, and the flag is
        not a prerequisite."""
        env = self._consume("rust-library-libm", RecursiveMakeBackend)
        values = functools.partial(self._backend_mk_values, env)

        clib = "$(DEPTH)/clib/libclib.a"
        rust_lib = "$(DEPTH)/x86_64-unknown-linux-gnu/release/libtest_library.a"

        self.assertEqual(values("shared", "STATIC_LIBS"), [clib, "-lm", rust_lib])
        self.assertEqual(values("shared", "STATIC_LIB_DEPS"), [clib, rust_lib])
        self.assertEqual(values("shared-nolibm", "STATIC_LIBS"), [clib, rust_lib])
        self.assertEqual(values("shared-nolibm", "STATIC_LIB_DEPS"), [clib, rust_lib])

    def test_rust_library_libm_darwin(self):
        """On Apple targets, libm is libSystem. -lm stays with the OS
        libraries, after the shared libraries, so that malloc and free keep
        binding to libmozglue."""
        env = self._get_environment(
            "rust-library-libm",
            substs={
                "OS_ARCH": "Darwin",
                "OS_TARGET": "Darwin",
                "RUST_TARGET": "aarch64-apple-darwin",
            },
        )
        env = self._consume("rust-library-libm", RecursiveMakeBackend, env=env)
        values = functools.partial(self._backend_mk_values, env)

        clib = "$(DEPTH)/clib/libclib.a"
        rust_lib = "$(DEPTH)/aarch64-apple-darwin/release/libtest_library.a"

        self.assertEqual(values("shared", "STATIC_LIBS"), [clib, rust_lib])
        self.assertEqual(values("shared", "STATIC_LIB_DEPS"), [clib, rust_lib])
        self.assertEqual(values("shared", "OS_LIBS"), ["-lm"])

    def test_jar_manifests_non_application(self):
        _, reg = self._dist_bin_registry(
            "jar-manifests-non-application", manifest="_tests"
        )

        self.assertIn(
            "jar-manifests/chrome/test/content/test/thing.js",
            [dest for dest, _ in reg],
        )

    def test_jar_manifests_renamed_wildcard(self):
        _, reg = self._dist_bin_registry("jar-manifest-renamed-wildcard")

        self.assertEqual(
            sorted(reg.paths()),
            [
                "chrome/browser/content/browser/icons/a.svg",
                "chrome/browser/content/browser/icons/b.svg",
            ],
        )

    def test_jar_manifests_generated_pp(self):
        env, reg = self._dist_bin_registry("jar-manifests-generated-pp")
        self.assertIn("chrome/test/content/test/made.js", reg.paths())

        rule = self._install_dist_bin_rule("jar-manifests-generated-pp")
        self.assertIn("$(DEPTH)/made.js", rule)

        m = InstallManifest(
            path=mozpath.join(env.topobjdir, "_build_manifests", "built", "misc")
        )
        built = FileRegistry()
        m.populate_registry(built)
        self.assertEqual(
            {dest: f.path for dest, f in built},
            {
                "dist/bin/chrome/test/content/test/renamed.js": mozpath.join(
                    env.topobjdir, "made.js"
                )
            },
        )

    def test_test_manifests_duplicate_support_files(self):
        """Ensure duplicate support-files in test manifests work."""
        env = self._consume(
            "test-manifests-duplicate-support-files", RecursiveMakeBackend
        )

        p = os.path.join(env.topobjdir, "_build_manifests", "install", "_test_files")
        m = InstallManifest(p)
        self.assertIn("testing/mochitest/tests/support-file.txt", m)

    def test_test_manifests_same_test_files(self):
        for name in (
            "test-manifest-shared-support",
            "test-manifests-duplicate-support-files",
            "test-manifests-written",
        ):
            contents = []
            for cls in (RecursiveMakeBackend, TestManifestBackend):
                env = self._consume(name, cls)
                with open(
                    os.path.join(
                        env.topobjdir, "_build_manifests", "install", "_test_files"
                    )
                ) as fh:
                    contents.append(fh.read())
            self.assertEqual(*contents)

    def test_install_manifests_package_tests(self):
        """Ensure test suites honor package_tests=False."""
        env = self._consume("test-manifests-package-tests", RecursiveMakeBackend)

        man_dir = mozpath.join(env.topobjdir, "_build_manifests", "install")
        self.assertTrue(os.path.isdir(man_dir))

        full = mozpath.join(man_dir, "_test_files")
        self.assertTrue(os.path.exists(full))

        m = InstallManifest(path=full)

        # Only mochitest.js should be in the install manifest.
        self.assertTrue("testing/mochitest/tests/mochitest.js" in m)

        # The path is odd here because we do not normalize at test manifest
        # processing time.  This is a fragile test because there's currently no
        # way to iterate the manifest.
        self.assertFalse("instrumentation/./not_packaged.java" in m)

    def test_program_paths(self):
        """PROGRAMs with various moz.build settings that change the destination should produce
        the expected paths in backend.mk."""
        env = self._consume("program-paths", RecursiveMakeBackend)

        expected = [
            ("dist-bin", "$(DEPTH)/dist/bin/dist-bin.prog"),
            ("dist-subdir", "$(DEPTH)/dist/bin/foo/dist-subdir.prog"),
            ("final-target", "$(DEPTH)/final/target/final-target.prog"),
            ("not-installed", "not-installed.prog"),
        ]
        prefix = "PROGRAM = "
        for subdir, expected_program in expected:
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                lines = fh.readlines()
                program = [
                    line.rstrip().split(prefix, 1)[1]
                    for line in lines
                    if line.startswith(prefix)
                ][0]
                self.assertEqual(program, expected_program)

    def test_macos_install_name(self):
        env = self._get_environment(
            "shared-lib-paths", substs={"OS_ARCH": "Darwin", "DLL_SUFFIX": ".dylib"}
        )
        self._consume("shared-lib-paths", RecursiveMakeBackend, env=env)

        with open(os.path.join(env.topobjdir, "dist-bin", "backend.mk")) as fh:
            content = fh.read()
        self.assertIn(
            "EXTRA_DSO_LDOPTS += -dynamiclib -install_name @rpath/libdist-bin.dylib "
            "-compatibility_version 1 -current_version 1\n",
            content,
        )
        self.assertNotIn("-Wl,-h,", content)

    def _shared_lib_dso_ldopts(self, substs, subdir="dist-bin"):
        env = self._get_environment("shared-lib-paths", substs=substs)
        self._consume("shared-lib-paths", RecursiveMakeBackend, env=env)

        with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
            return [l.rstrip() for l in fh if l.startswith("EXTRA_DSO_LDOPTS")]

    def test_soname(self):
        self.assertEqual(
            self._shared_lib_dso_ldopts({"OS_ARCH": "Linux", "OS_TARGET": "Linux"}),
            ["EXTRA_DSO_LDOPTS += -Wl,-h,libdist-bin.so"],
        )

    def test_soname_netbsd(self):
        self.assertEqual(
            self._shared_lib_dso_ldopts({"OS_ARCH": "NetBSD", "OS_TARGET": "NetBSD"}),
            ["EXTRA_DSO_LDOPTS += -Wl,-soname,libdist-bin.so"],
        )

    def test_host_cpp_prog_link(self):
        env = self._consume("host-cpp-link", RecursiveMakeBackend)

        with open(os.path.join(env.topobjdir, "cpp", "backend.mk")) as fh:
            self.assertIn("HOST_CPP_PROG_LINK := 1\n", fh.readlines())
        with open(os.path.join(env.topobjdir, "conly", "backend.mk")) as fh:
            self.assertNotIn("HOST_CPP_PROG_LINK := 1\n", fh.readlines())
        with open(os.path.join(env.topobjdir, "conly-cpplib", "backend.mk")) as fh:
            self.assertIn("HOST_CPP_PROG_LINK := 1\n", fh.readlines())
        with open(os.path.join(env.topobjdir, "simple", "backend.mk")) as fh:
            lines = fh.readlines()
        self.assertIn("HOST_SIMPLE_PROGRAMS += host_asimple\n", lines)
        self.assertIn("HOST_CPP_PROG_LINK := 1\n", lines)
        self.assertEqual(
            [l for l in lines if l.startswith(("HOST_PROGRAMS_", "INSTALL_TARGETS"))],
            [
                "HOST_PROGRAMS_EXECUTABLES += host_asimple\n",
                "HOST_PROGRAMS_DEST := $(DEPTH)/dist/host/bin\n",
                "HOST_PROGRAMS_TARGET := host\n",
                "INSTALL_TARGETS += HOST_PROGRAMS\n",
            ],
        )

    def _windows_shared_lib_dso_ldopts(self, cc_type, subdir="dist-bin", **substs):
        return self._shared_lib_dso_ldopts(
            {
                "OS_ARCH": "WINNT",
                "CC_TYPE": cc_type,
                "DLL_PREFIX": "",
                "DLL_SUFFIX": ".dll",
                "LIB_PREFIX": "",
                "IMPORT_LIB_SUFFIX": "lib",
                **substs,
            },
            subdir,
        )

    def test_mingw_import_library(self):
        self.assertEqual(
            self._windows_shared_lib_dso_ldopts("clang"),
            [
                "EXTRA_DSO_LDOPTS += -Wl,-pdb,dist-bin.pdb -Wl,--out-implib "
                "-Wl,dist-bin.lib"
            ],
        )

    def test_mingw_shared_library_pdb_copy_pdbs(self):
        self.assertEqual(
            self._windows_shared_lib_dso_ldopts("clang", MOZ_COPY_PDBS="1"),
            [
                "EXTRA_DSO_LDOPTS += -Wl,-pdb,dist-bin.pdb -Wl,--out-implib "
                "-Wl,dist-bin.lib"
            ],
        )

    def test_clang_cl_import_library(self):
        self.assertEqual(
            self._windows_shared_lib_dso_ldopts("clang-cl"),
            ["EXTRA_DSO_LDOPTS += -PDB:dist-bin.pdb -IMPLIB:dist-bin.lib"],
        )

    def test_clang_cl_shared_library_pdb_copy_pdbs(self):
        self.assertEqual(
            self._windows_shared_lib_dso_ldopts("clang-cl", MOZ_COPY_PDBS="1"),
            ["EXTRA_DSO_LDOPTS += -PDB:../dist/bin/dist-bin.pdb -IMPLIB:dist-bin.lib"],
        )

    def test_clang_cl_shared_library_pdb_copy_pdbs_not_installed(self):
        self.assertEqual(
            self._windows_shared_lib_dso_ldopts(
                "clang-cl", "not-installed", MOZ_COPY_PDBS="1"
            ),
            ["EXTRA_DSO_LDOPTS += -PDB:not-installed.pdb -IMPLIB:not-installed.lib"],
        )

    def _program_ldflags(self, cc_type, subdir, **substs):
        env = self._get_environment(
            "program-paths",
            substs={"OS_ARCH": "WINNT", "CC_TYPE": cc_type, **substs},
        )
        self._consume("program-paths", RecursiveMakeBackend, env=env)

        with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
            return [l.rstrip() for l in fh if ": LDFLAGS += " in l]

    def test_clang_cl_program_pdb(self):
        self.assertEqual(
            self._program_ldflags("clang-cl", "dist-bin"),
            ["$(DEPTH)/dist/bin/dist-bin.prog: LDFLAGS += -PDB:dist-bin.pdb"],
        )

    def test_clang_cl_program_pdb_copy_pdbs(self):
        self.assertEqual(
            self._program_ldflags("clang-cl", "dist-bin", MOZ_COPY_PDBS="1"),
            [
                "$(DEPTH)/dist/bin/dist-bin.prog: LDFLAGS += "
                "-PDB:../dist/bin/dist-bin.pdb"
            ],
        )

    def test_clang_cl_simple_program_pdb_copy_pdbs(self):
        self.assertEqual(
            self._program_ldflags("clang-cl", "dist-bin-simple", MOZ_COPY_PDBS="1"),
            ["simple.prog: LDFLAGS += -PDB:simple.pdb"],
        )

    def test_mingw_program_pdb(self):
        self.assertEqual(
            self._program_ldflags("clang", "dist-bin"),
            [
                "$(DEPTH)/dist/bin/dist-bin.prog: LDFLAGS += "
                "-Wl,-pdb,../dist/bin/dist-bin.pdb"
            ],
        )

    def test_mingw_simple_program_pdb(self):
        self.assertEqual(
            self._program_ldflags("clang", "dist-bin-simple"),
            ["simple.prog: LDFLAGS += -Wl,-pdb,simple.pdb"],
        )

    def test_program_pdb_not_windows(self):
        for subdir in ("dist-bin", "dist-bin-simple"):
            self.assertEqual(
                self._program_ldflags("clang", subdir, OS_ARCH="Darwin"), []
            )

    def _host_ldflags(self, name, subdir, host_cc_type="clang-cl", **substs):
        env = self._get_environment(
            name,
            substs={"HOST_OS_ARCH": "WINNT", "HOST_CC_TYPE": host_cc_type, **substs},
        )
        self._consume(name, RecursiveMakeBackend, env=env)

        with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
            return [l.rstrip() for l in fh if ": HOST_LDFLAGS += " in l]

    def test_clang_cl_host_program_pdb(self):
        self.assertEqual(
            self._host_ldflags("host-cpp-link", "cpp"),
            ["$(DEPTH)/dist/host/bin/cpphost: HOST_LDFLAGS += -PDB:cpphost.pdb"],
        )

    def test_clang_host_program_pdb(self):
        self.assertEqual(
            self._host_ldflags("host-cpp-link", "cpp", "clang"),
            ["$(DEPTH)/dist/host/bin/cpphost: HOST_LDFLAGS += -DEBUG -PDB:cpphost.pdb"],
        )

    def test_clang_cl_host_simple_program_pdb(self):
        self.assertEqual(
            self._host_ldflags("host-cpp-link", "simple"),
            ["host_asimple: HOST_LDFLAGS += -PDB:host_asimple.pdb"],
        )

    def test_clang_cl_host_shared_library_pdb(self):
        self.assertEqual(
            self._host_ldflags("clang-plugin", "plugin"),
            ["libclang-plugin.so: HOST_LDFLAGS += -DEBUG -PDB:libclang-plugin.pdb"],
        )

    def test_host_pdb_not_windows(self):
        self.assertEqual(
            self._host_ldflags("host-cpp-link", "cpp", "clang", HOST_OS_ARCH="Linux"),
            [],
        )
        self.assertEqual(
            self._host_ldflags("clang-plugin", "plugin", "clang", HOST_OS_ARCH="Linux"),
            [],
        )

    def test_per_source_object_deps(self):
        env = self._consume("per-source-object-deps", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            lines = fh.readlines()

        self.assertIn("ASFILES += gen.s\n", lines)
        self.assertIn(
            "gen.$(OBJ_SUFFIX): gen.s include.S $(srcdir)/included.inc\n", lines
        )
        self.assertIn("ASFILES += $(srcdir)/static.s\n", lines)
        self.assertIn(
            "static.$(OBJ_SUFFIX): $(srcdir)/static.s $(srcdir)/included.inc\n", lines
        )
        self.assertEqual([l for l in lines if l.startswith("plain.$(OBJ_SUFFIX)")], [])

    def test_no_pgo_source(self):
        env = self._consume("no-pgo-source", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "backend.mk")) as fh:
            lines = fh.readlines()

        self.assertIn("unprofiled.$(OBJ_SUFFIX): COMPUTED_PGO_CFLAGS :=\n", lines)
        self.assertNotIn("profiled.$(OBJ_SUFFIX): COMPUTED_PGO_CFLAGS :=\n", lines)

    def _syms_rules(self, name, target):
        return [
            f"syms:: {name}_syms.track",
            f"{name}_syms.track: {target}",
            "\t$(call py_action,dumpsymbols $@,$(abspath $<) "
            "$(abspath $@) $(DUMP_SYMBOLS_FLAGS))",
        ]

    def _syms_lines(self, name, subdirs, **substs):
        env = self._get_environment(name, substs=substs)
        self._consume(name, RecursiveMakeBackend, env=env)
        result = {}
        for subdir in subdirs:
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                result[subdir] = [
                    l.rstrip("\n")
                    for l in fh
                    if "syms" in l or "PDB" in l or "dumpsymbols" in l
                ]
        return result

    def test_dump_syms_rules(self):
        rules = self._syms_rules
        self.assertEqual(
            self._syms_lines(
                "program-paths",
                (
                    "dist-bin",
                    "dist-subdir",
                    "not-installed",
                    "dist-bin-simple",
                    "final-target",
                    "dist-bin-sibling",
                ),
                MOZ_CRASHREPORTER="1",
            ),
            {
                "dist-bin": rules("dist-bin.prog", "$(DEPTH)/dist/bin/dist-bin.prog"),
                "dist-subdir": rules(
                    "dist-subdir.prog", "$(DEPTH)/dist/bin/foo/dist-subdir.prog"
                ),
                "not-installed": rules("not-installed.prog", "not-installed.prog"),
                "dist-bin-simple": rules("simple.prog", "simple.prog"),
                "final-target": [],
                "dist-bin-sibling": [],
            },
        )

    def test_dump_syms_no_crashreporter(self):
        self.assertEqual(
            self._syms_lines("program-paths", ("dist-bin", "dist-bin-simple")),
            {"dist-bin": [], "dist-bin-simple": []},
        )

    def test_dump_syms_copy_pdbs(self):
        self.assertEqual(
            self._syms_lines(
                "program-paths",
                ("dist-bin", "dist-bin-simple", "dist-subdir"),
                MOZ_CRASHREPORTER="1",
                MOZ_COPY_PDBS="1",
                OS_ARCH="WINNT",
                CC_TYPE="clang-cl",
            ),
            {
                "dist-bin": [
                    "$(DEPTH)/dist/bin/dist-bin.prog: LDFLAGS +="
                    " -PDB:../dist/bin/dist-bin.pdb",
                    "MAIN_PDB_FILES += $(DEPTH)/dist/bin/dist-bin.pdb",
                    "MAIN_PDB_DEST := $(DEPTH)/dist/bin",
                    "MAIN_PDB_TARGET = syms",
                    "INSTALL_TARGETS += MAIN_PDB",
                ],
                "dist-bin-simple": [
                    "simple.prog: LDFLAGS += -PDB:simple.pdb",
                    "MAIN_PDB_FILES += simple.pdb",
                    "MAIN_PDB_DEST := $(DEPTH)/dist/bin",
                    "MAIN_PDB_TARGET = syms",
                    "INSTALL_TARGETS += MAIN_PDB",
                ],
                "dist-subdir": [
                    "$(DEPTH)/dist/bin/foo/dist-subdir.prog: LDFLAGS +="
                    " -PDB:../dist/bin/foo/dist-subdir.pdb",
                    "MAIN_PDB_FILES += $(DEPTH)/dist/bin/foo/dist-subdir.pdb",
                    "MAIN_PDB_DEST := $(DEPTH)/dist/bin/foo",
                    "MAIN_PDB_TARGET = syms",
                    "INSTALL_TARGETS += MAIN_PDB",
                ],
            },
        )

    def test_dump_syms_copy_pdbs_not_windows(self):
        self.assertEqual(
            self._syms_lines(
                "program-paths",
                ("dist-bin", "dist-bin-simple"),
                MOZ_CRASHREPORTER="1",
                MOZ_COPY_PDBS="1",
            ),
            {"dist-bin": [], "dist-bin-simple": []},
        )

    def test_dump_syms_copy_pdbs_shared_library(self):
        def pdb_files(cc_type):
            lines = self._syms_lines(
                "shared-lib-paths",
                ("dist-bin",),
                MOZ_COPY_PDBS="1",
                OS_ARCH="WINNT",
                CC_TYPE=cc_type,
                DLL_PREFIX="",
                DLL_SUFFIX=".dll",
                LIB_PREFIX="",
                IMPORT_LIB_SUFFIX="lib",
            )
            return [l for l in lines["dist-bin"] if l.startswith("MAIN_PDB_FILES")]

        self.assertEqual(pdb_files("clang"), ["MAIN_PDB_FILES += dist-bin.pdb"])
        self.assertEqual(
            pdb_files("clang-cl"),
            ["MAIN_PDB_FILES += $(DEPTH)/dist/bin/dist-bin.pdb"],
        )

    def test_dump_syms_copy_pdbs_rust_program(self):
        self.assertEqual(
            self._syms_lines(
                "rust-programs",
                ("code",),
                MOZ_COPY_PDBS="1",
                OS_ARCH="WINNT",
                HOST_OS_ARCH="WINNT",
            ),
            {
                "code": [
                    "MAIN_PDB_FILES += "
                    "$(DEPTH)/i686-pc-windows-msvc/release/target.pdb",
                    "MAIN_PDB_DEST := $(DEPTH)/dist/bin",
                    "MAIN_PDB_TARGET = syms",
                    "INSTALL_TARGETS += MAIN_PDB",
                ]
            },
        )

    def test_dump_syms_copy_pdbs_cpp_unit_tests(self):
        self.assertEqual(
            self._syms_lines(
                "cpp-unit-tests",
                ("",),
                MOZ_COPY_PDBS="1",
                OS_ARCH="WINNT",
                CC_TYPE="clang-cl",
            ),
            {
                "": [
                    "CPP_UNIT_TESTS_PDB_FILES += TestOne.pdb",
                    "CPP_UNIT_TESTS_PDB_DEST = $(DEPTH)/dist/cppunittests",
                    "CPP_UNIT_TESTS_PDB_TARGET = syms",
                    "INSTALL_TARGETS += CPP_UNIT_TESTS_PDB",
                    "TestOne: LDFLAGS += -PDB:TestOne.pdb",
                    "MAIN_PDB_FILES += TestOne.pdb",
                    "MAIN_PDB_DEST := $(DEPTH)/dist/bin",
                    "MAIN_PDB_TARGET = syms",
                    "INSTALL_TARGETS += MAIN_PDB",
                    "CPP_UNIT_TESTS_PDB_FILES += TestTwo.pdb",
                    "TestTwo: LDFLAGS += -PDB:TestTwo.pdb",
                    "MAIN_PDB_FILES += TestTwo.pdb",
                ]
            },
        )

    def test_dump_syms_profile_generate(self):
        self.assertEqual(
            self._syms_lines(
                "program-paths",
                ("dist-bin-simple", "dist-bin"),
                MOZ_CRASHREPORTER="1",
                MOZ_PROFILE_GENERATE="1",
            ),
            {
                "dist-bin-simple": [],
                "dist-bin": self._syms_rules(
                    "dist-bin.prog", "$(DEPTH)/dist/bin/dist-bin.prog"
                ),
            },
        )

    def test_dump_syms_output_category(self):
        self.assertEqual(
            self._syms_lines(
                "shared-library-output-category",
                ("without-output-category", "with-output-category"),
                MOZ_CRASHREPORTER="1",
            ),
            {
                "without-output-category": self._syms_rules(
                    "libwithout-category.so",
                    "$(DEPTH)/dist/bin/libwithout-category.so",
                ),
                "with-output-category": [],
            },
        )

    def test_lto_object_path(self):
        env = self._consume("lto-object-path", RecursiveMakeBackend)

        expected = {
            "prog": "$(DEPTH)/dist/bin/aprog.prog: LDFLAGS += "
            "-Wl,-object_path_lto,aprog.prog.lto.o/\n",
            "simple": "asimple.prog: LDFLAGS += "
            "-Wl,-object_path_lto,asimple.prog.lto.o/\n",
            "shared": "$(DEPTH)/dist/bin/libashared.so: LDFLAGS += "
            "-Wl,-object_path_lto,libashared.so.lto.o/\n",
        }
        for subdir, line in expected.items():
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                self.assertIn(line, fh.readlines())

    def test_lto_object_path_disabled(self):
        env = self._consume("program-paths", RecursiveMakeBackend)

        for subdir in ("dist-bin", "not-installed"):
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                content = fh.read()
            self.assertNotIn("-object_path_lto", content)

    def test_relrhack_link_deps(self):
        """Test that shared libraries, and not programs, link against and wait
        for the relrhack linker and the injected object."""
        env = self._consume("relrhack", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "lib", "backend.mk")) as fh:
            lib_content = fh.read()
        self.assertIn("libfoo.so: $(DEPTH)/elfhack/ld.lld\n", lib_content)
        self.assertIn("libfoo.so: $(DEPTH)/elfhack/inject/x86_64.o\n", lib_content)

        with open(mozpath.join(env.topobjdir, "prog", "backend.mk")) as fh:
            self.assertNotIn("elfhack", fh.read())

        with open(mozpath.join(env.topobjdir, "root-deps.mk")) as fh:
            deps = fh.read()
        self.assertIn("lib/target: elfhack/host\n", deps)
        self.assertIn("lib/target: elfhack/inject/target-objects\n", deps)
        self.assertNotIn("prog/target: elfhack", deps)

    def test_extra_link_deps(self):
        """Test that EXTRA_LINK_DEPS is handled properly."""
        env = self._consume("extra-link-deps", RecursiveMakeBackend)

        subdir_backend = mozpath.join(env.topobjdir, "subdir", "backend.mk")
        with open(subdir_backend) as fh:
            subdir_content = fh.read()
        self.assertIn(
            "extra-link-deps-program: $(srcdir)/dep.txt",
            subdir_content,
        )
        self.assertIn(
            "extra-link-deps-program: generated.plist",
            subdir_content,
        )
        self.assertIn("generated.plist:", subdir_content)

        root_backend = mozpath.join(env.topobjdir, "backend.mk")
        with open(root_backend) as fh:
            root_content = fh.read()
        self.assertNotIn("generated.plist:", root_content)

        sharedlib_backend = mozpath.join(env.topobjdir, "sharedlib", "backend.mk")
        with open(sharedlib_backend) as fh:
            sharedlib_content = fh.read()
        self.assertIn(
            "libextra-link-deps-lib.so: libextra-link-deps-lib.so.symbols",
            sharedlib_content,
        )
        self.assertIn(
            "libextra-link-deps-lib.so: generated.rsp",
            sharedlib_content,
        )
        self.assertIn("COMPUTED_LDFLAGS += @generated.rsp", sharedlib_content)
        # A response file the link reads has to be written before the link, so
        # its rule belongs to the directory rather than the top level.
        self.assertIn("generated.rsp:", sharedlib_content)
        self.assertNotIn("generated.rsp:", root_content)

        # A response file no link reads keeps its rule at the top level, where
        # a consumer in another directory can still see it.
        unrelated_backend = mozpath.join(env.topobjdir, "unrelated", "backend.mk")
        with open(unrelated_backend) as fh:
            unrelated_content = fh.read()
        self.assertIn("unrelated.rsp:", root_content)
        self.assertNotIn("unrelated.rsp:", unrelated_content)

        # nested/deep.rsp and other/deep.rsp share a base name and only the
        # first is linked against, so the two are told apart by path.
        self.assertIn("nested/deep.rsp:", sharedlib_content)
        self.assertNotIn("sharedlib/nested/deep.rsp:", root_content)
        self.assertNotIn("other/deep.rsp:", sharedlib_content)
        self.assertIn("sharedlib/other/deep.rsp:", root_content)

    def test_shared_library_output_category(self):
        """SharedLibrary with output_category should be excluded from
        syms_targets, since the default %/syms: %/target static pattern in
        recurse.mk doesn't apply to non-default tier libs."""
        env = self._consume("shared-library-output-category", RecursiveMakeBackend)

        root_path = mozpath.join(env.topobjdir, "root.mk")
        with open(root_path) as fh:
            content = fh.read()

        syms_line = next(
            (l for l in content.splitlines() if l.startswith("syms_targets :=")),
            "",
        )

        self.assertIn("without-output-category/syms", syms_line)
        self.assertNotIn("with-output-category/syms", syms_line)

    def test_shared_lib_paths(self):
        """SHARED_LIBRARYs with various moz.build settings that change the destination should
        produce the expected paths in backend.mk."""
        env = self._consume("shared-lib-paths", RecursiveMakeBackend)

        expected = [
            ("dist-bin", "$(DEPTH)/dist/bin/libdist-bin.so"),
            ("dist-subdir", "$(DEPTH)/dist/bin/foo/libdist-subdir.so"),
            ("final-target", "$(DEPTH)/final/target/libfinal-target.so"),
            ("not-installed", "libnot-installed.so"),
        ]
        prefix = "SHARED_LIBRARY := "
        for subdir, expected_shared_lib in expected:
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                lines = fh.readlines()
                shared_lib = [
                    line.rstrip().split(prefix, 1)[1]
                    for line in lines
                    if line.startswith(prefix)
                ][0]
                self.assertEqual(shared_lib, expected_shared_lib)

    def test_shared_lib_import_lib_paths(self):
        """On Windows, import libraries are installed to dist/lib, mirroring
        DIST_SUBDIR so that same-named libraries don't collide."""
        env = self._get_environment(
            "shared-lib-paths-windows", srcdir_name="shared-lib-paths"
        )
        env = self._consume("shared-lib-paths", RecursiveMakeBackend, env=env)

        def backend_mk(subdir):
            with open(os.path.join(env.topobjdir, subdir, "backend.mk")) as fh:
                return fh.read()

        self.assertIn(
            "IMPORT_LIB_DEST := $(DEPTH)/dist/lib/foo\n",
            backend_mk("dist-subdir"),
        )
        self.assertNotIn("IMPORT_LIB_DEST", backend_mk("not-installed"))

    RES_RECIPE = [
        "$(REPORT_BUILD)",
        "$(call BUILDSTATUS,START_Res $@)",
        "$(PYTHON3) $(topsrcdir)/config/create_res.py $(COMPUTED_RCFLAGS) -o $@ $<",
        "$(call BUILDSTATUS,END_Res $@)",
    ]

    def test_windows_resources(self):
        env = self._consume("windows-resources", RecursiveMakeBackend)

        def resource_rules(subdir):
            with open(mozpath.join(env.topobjdir, subdir, "backend.mk")) as fh:
                return [
                    l.strip()
                    for l in fh
                    if re.search(
                        r"\.r(c|es)\b|create_r|_R(c|es) |REPORT_BUILD|RCFLAGS \+=", l
                    )
                ]

        def rcflags(subdir, define, *local_includes):
            return " ".join([
                f"COMPUTED_RCFLAGS += -D{define}",
                f"-I{env.topsrcdir}/{subdir}",
                f"-I{env.topobjdir}/{subdir}",
                *(f"-I{env.topsrcdir}/{d}" for d in local_includes),
                f"-I{env.topobjdir}/dist/include",
            ])

        self.assertEqual(
            resource_rules("program"),
            [
                rcflags("program", "FOO", "library"),
                "$(DEPTH)/dist/bin/prog.exe: prog.exe.res",
                "prog.exe.rc: $(srcdir)/prog.rc $(topsrcdir)/config/create_rc.py",
                "$(call BUILDSTATUS,START_Rc $@)",
                "$(PYTHON3) $(topsrcdir)/config/create_rc.py 'prog.exe' --include "
                "'$(srcdir)/prog.rc' --dep-file '$(MDDEPDIR)/$@.d'",
                "$(call BUILDSTATUS,END_Rc $@)",
                "-include $(MDDEPDIR)/prog.exe.rc.d",
                "prog.exe.res: prog.exe.rc $(topsrcdir)/config/create_res.py",
                *self.RES_RECIPE,
                "with_manifest.exe: with_manifest.exe.res",
                "with_manifest.exe.rc: $(srcdir)/prog.rc "
                "$(topsrcdir)/config/create_rc.py",
                "$(call BUILDSTATUS,START_Rc $@)",
                "$(PYTHON3) $(topsrcdir)/config/create_rc.py 'with_manifest.exe' "
                "--include '$(srcdir)/prog.rc' --dep-file '$(MDDEPDIR)/$@.d'",
                "$(call BUILDSTATUS,END_Rc $@)",
                "-include $(MDDEPDIR)/with_manifest.exe.rc.d",
                "with_manifest.exe.res: with_manifest.exe.rc "
                "$(topsrcdir)/config/create_res.py",
                *self.RES_RECIPE,
            ],
        )
        self.assertEqual(
            resource_rules("library"),
            [
                "$(DEPTH)/dist/bin/lib.dll: lib.dll.res",
                "lib.dll.res: $(srcdir)/lib.rc $(topsrcdir)/config/create_res.py",
                *self.RES_RECIPE,
                rcflags("library", "BAR"),
            ],
        )

    def test_compiler_plugin(self):
        env = self._consume("clang-plugin", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "root-deps.mk")) as fh:
            lines = sorted(l.strip() for l in fh if l.rstrip().endswith("plugin/host"))
        self.assertEqual(
            lines,
            [
                "consumer/target-objects: plugin/host",
                "plugin/tests/target-objects: plugin/host",
                "program/target-objects: plugin/host",
                "program/target: plugin/host",
                "wasm/pre-compile: plugin/host",
                "wasm/target-objects: plugin/host",
            ],
        )

    def test_licenses_json(self):
        """LICENSES declarations are aggregated into licenses.json."""
        env = self._consume("licenses", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "licenses.json")) as fh:
            licenses = json.load(fh)["licenses"]

        by_id = {license["id"]: license for license in licenses}
        self.assertEqual(sorted(by_id), ["MIT", "mylib"])

        mit = by_id["MIT"]
        self.assertEqual(mit["title"], "MIT License")
        self.assertEqual(mit["spdx"], "MIT")
        self.assertFalse(mit["html"])
        self.assertIn("Permission is hereby granted", mit["text"])
        # The explicit path plus the path-scoped LICENSED_UNDER entry. The
        # declaring directory itself is not listed, because paths narrowed it.
        self.assertEqual(
            mit["paths"], ["lib/vendor/dep.js", "third_party/rust/byteorder"]
        )

        mylib = by_id["mylib"]
        self.assertEqual(mylib["declared_in"], "lib")
        self.assertEqual(mylib["notice"], "Copyright 2026 Somebody.")
        self.assertTrue(mylib["html"])
        self.assertEqual(mylib["paths"], [])
        self.assertEqual(mylib["acknowledgement"], "Portions are copyright Somebody.")
        self.assertIsNone(mit["acknowledgement"])

    def test_sbom_inputs_json(self):
        """The traversed directories are listed for the SBOM."""
        env = self._consume("licenses", RecursiveMakeBackend)

        with open(mozpath.join(env.topobjdir, "sbom-inputs.json")) as fh:
            self.assertIn("lib", json.load(fh)["directories"])

    def test_sbom_inputs_rust(self):
        """The target Rust edges the build compiles by default are listed."""

        def rust(name):
            env = self._consume(name, RecursiveMakeBackend)
            with open(mozpath.join(env.topobjdir, "sbom-inputs.json")) as fh:
                return json.load(fh)["rust"]

        self.assertEqual(
            rust("rust-library-features"),
            [{"cargo_file": "Cargo.toml", "features": ["cantlivewithout", "musthave"]}],
        )
        self.assertEqual(
            rust("rust-programs"), [{"cargo_file": "code/Cargo.toml", "features": []}]
        )
        self.assertEqual(
            rust("rust-program-output-category"),
            [{"cargo_file": "without-output-category/Cargo.toml", "features": []}],
        )


if __name__ == "__main__":
    main()
