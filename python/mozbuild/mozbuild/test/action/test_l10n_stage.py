# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import mozpack.path as mozpath
from mozunit import main

from mozbuild.action import l10n_stage
from mozbuild.action.l10n_stage import MissingJarSource, stage_locale
from mozbuild.frontend.jar_manifest import (
    AB_CD_TOKEN,
    JarEntry,
    JarSection,
    LocaleTemplate,
)
from mozbuild.frontend.l10n_manifest import (
    MANIFEST_VERSION,
    L10nManifest,
    L10nManifestContextData,
    write_l10n_manifest,
)


def _necko_manifest():
    return L10nManifest(
        version=MANIFEST_VERSION,
        moz_app_id="{abcd}",
        moz_app_version="121.0",
        moz_app_displayname="Firefox",
        moz_build_app="mobile/android",
        contexts=[
            L10nManifestContextData(
                relsrcdir="netwerk/locales",
                locale_relsrcdir="netwerk/locales",
                install_subdir="",
                defines={},
                jar_sections=[
                    JarSection(
                        name=LocaleTemplate(f"chrome/{AB_CD_TOKEN}"),
                        base="",
                        relativesrcdir="dom/locales",
                        chrome_manifests=(),
                        entries=(
                            JarEntry(
                                source=LocaleTemplate("necko.properties"),
                                output=LocaleTemplate(
                                    f"locale/{AB_CD_TOKEN}/necko/necko.properties"
                                ),
                                is_locale=True,
                                preprocess=False,
                            ),
                        ),
                    )
                ],
            )
        ],
    )


def _two_section_manifest():
    def section(name, chrome_packages, sources):
        return JarSection(
            name=LocaleTemplate(name),
            base="",
            relativesrcdir="",
            chrome_manifests=tuple(
                LocaleTemplate(
                    f"locale {package} {AB_CD_TOKEN} %locale/{AB_CD_TOKEN}/{package}/"
                )
                for package in chrome_packages
            ),
            entries=tuple(
                JarEntry(
                    source=LocaleTemplate(source),
                    output=LocaleTemplate(f"locale/{AB_CD_TOKEN}/{name}/{source}"),
                    is_locale=True,
                    preprocess=False,
                )
                for source in sources
            ),
        )

    return L10nManifest(
        version=MANIFEST_VERSION,
        moz_app_id="{abcd}",
        moz_app_version="121.0",
        moz_app_displayname="Firefox",
        moz_build_app="browser",
        contexts=[
            L10nManifestContextData(
                relsrcdir="app/locales",
                locale_relsrcdir="app/locales",
                install_subdir="",
                defines={},
                jar_sections=[
                    section("zeta", ["zulu", "alpha"], ["zulu.properties"]),
                    section("alpha", ["one"], ["one.properties"]),
                ],
            )
        ],
    )


def _comm_manifest():
    return L10nManifest(
        version=MANIFEST_VERSION,
        moz_app_id="{abcd}",
        moz_app_version="121.0",
        moz_app_displayname="Thunderbird",
        moz_build_app="comm/mail",
        contexts=[
            L10nManifestContextData(
                relsrcdir="comm/mail/locales",
                locale_relsrcdir="mail/locales",
                install_subdir="",
                defines={},
                jar_sections=[
                    JarSection(
                        name=LocaleTemplate(f"chrome/{AB_CD_TOKEN}"),
                        base="",
                        relativesrcdir="",
                        chrome_manifests=(),
                        entries=(
                            JarEntry(
                                source=LocaleTemplate("chrome/messenger/messenger.dtd"),
                                output=LocaleTemplate(
                                    f"locale/{AB_CD_TOKEN}/messenger/messenger.dtd"
                                ),
                                is_locale=True,
                                preprocess=False,
                            ),
                        ),
                    )
                ],
            )
        ],
    )


class TestCommLocaleRelsrcdir(unittest.TestCase):
    """comm-central localizes from commtopsrcdir, so its merge tree paths
    drop the comm/ prefix that relsrcdir carries.
    """

    def test_merge_source_drops_the_comm_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path = root / "l10n-manifest.json"
            write_l10n_manifest(_comm_manifest(), manifest_path)
            src = root / "merge-dir" / "de" / "mail" / "chrome" / "messenger"
            src.mkdir(parents=True)
            (src / "messenger.dtd").write_text("<!-- de -->\n", encoding="utf-8")
            dest = root / "stage"
            stage_locale(
                locale="de",
                manifest_path=manifest_path,
                merge_tree=root / "merge-dir" / "de",
                dest_xpi_stage=dest,
                topsrcdir=root / "src",
                topobjdir=root / "obj",
            )
            staged = dest / "chrome" / "de" / "locale" / "de" / "messenger"
            self.assertEqual(
                (staged / "messenger.dtd").read_text(encoding="utf-8"),
                "<!-- de -->\n",
            )

    def test_en_us_source_keeps_the_comm_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path = root / "l10n-manifest.json"
            write_l10n_manifest(_comm_manifest(), manifest_path)
            src = (
                root
                / "src"
                / "comm"
                / "mail"
                / "locales"
                / "en-US"
                / "chrome"
                / "messenger"
            )
            src.mkdir(parents=True)
            (src / "messenger.dtd").write_text("<!-- en-US -->\n", encoding="utf-8")
            dest = root / "stage"
            stage_locale(
                locale="en-US",
                manifest_path=manifest_path,
                merge_tree=root / "merge-dir" / "en-US",
                dest_xpi_stage=dest,
                topsrcdir=root / "src",
                topobjdir=root / "obj",
            )
            staged = dest / "chrome" / "en-US" / "locale" / "en-US" / "messenger"
            self.assertEqual(
                (staged / "messenger.dtd").read_text(encoding="utf-8"),
                "<!-- en-US -->\n",
            )


class TestDepFile(unittest.TestCase):
    def test_dep_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path = root / "l10n-manifest.json"
            write_l10n_manifest(_comm_manifest(), manifest_path)
            merge_tree = root / "merge-dir" / "de"
            src = merge_tree / "mail" / "chrome" / "messenger"
            src.mkdir(parents=True)
            (src / "messenger.dtd").write_text("<!-- de -->\n", encoding="utf-8")
            (merge_tree / "coverage.json").write_text("{}\n", encoding="utf-8")
            dep_file = root / "deps" / "de.stage.stamp.pp"
            stage_locale(
                locale="de",
                manifest_path=manifest_path,
                merge_tree=merge_tree,
                dest_xpi_stage=root / "stage",
                topsrcdir=root / "src",
                topobjdir=root / "obj",
                dep_file=str(dep_file),
                dep_target="de.stage.stamp",
            )

            deps = " ".join(
                sorted(
                    mozpath.normsep(str(p))
                    for p in (
                        merge_tree / "coverage.json",
                        manifest_path,
                        src / "messenger.dtd",
                    )
                )
            )
            self.assertEqual(dep_file.read_text(), f"de.stage.stamp: {deps}\n{deps}:\n")

    def test_dep_file_skips_preprocessed_sources_in_dest(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "stage"
            dest.mkdir()
            src = dest / "generated.inc"
            src.write_text("#define FOO\n", encoding="utf-8")
            state = SimpleNamespace(dest=dest, reads=set())
            l10n_stage._stage_entry(state, str(src), str(dest / "out.txt"), True, {})
            self.assertEqual(state.reads, set())

    def test_dep_file_preprocessed_includes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "stage"
            dest.mkdir()
            src = root / "src.inc"
            included = root / "included.inc"
            src.write_text("#include included.inc\n", encoding="utf-8")
            included.write_text("included\n", encoding="utf-8")
            state = SimpleNamespace(dest=dest, reads=set())
            l10n_stage._stage_entry(state, str(src), str(dest / "out.txt"), True, {})
            self.assertEqual(
                {mozpath.normsep(p) for p in state.reads},
                {mozpath.normsep(str(src)), mozpath.normsep(str(included))},
            )

    def test_dep_file_localized_generated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = mozpath.normsep(tmp)
            script = f"{root}/gen.py"
            with open(script, "w", encoding="utf-8") as fh:
                fh.write(
                    "def main(output, *inputs, locale):\n"
                    "    output.write(b'x')\n"
                    "    return {'returned.txt'}\n"
                )
            state = SimpleNamespace(
                locale="de",
                dest=f"{root}/stage",
                topsrcdir=f"{root}/src",
                merge_tree=f"{root}/merge",
                reads=set(),
            )
            context = SimpleNamespace(
                relsrcdir="app", locale_relsrcdir="app", install_subdir=""
            )
            gen = SimpleNamespace(
                script=script,
                method="main",
                inputs=["input.txt"],
                outputs=["out.txt"],
                force=True,
            )
            l10n_stage._run_localized_generated(state, context, gen)
            self.assertEqual(
                state.reads, {script, f"{root}/src/app/input.txt", "returned.txt"}
            )

    def test_dep_file_wildcard_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = mozpath.normsep(tmp)
            nested = Path(root) / "src" / "app" / "en-US" / "nested"
            nested.mkdir(parents=True)
            (nested / "a.ftl").write_text("a\n", encoding="utf-8")
            state = SimpleNamespace(topsrcdir=f"{root}/src", reads=set())
            dirs = SimpleNamespace(relsrcdir="app")
            matches = list(
                l10n_stage._expand_wildcard_jar_source(
                    state, dirs, "en-US/**/*.ftl", False
                )
            )
            self.assertEqual(
                matches, [(f"{root}/src/app/en-US/nested/a.ftl", "nested/a.ftl")]
            )
            self.assertEqual(
                state.reads,
                {f"{root}/src/app/en-US", f"{root}/src/app/en-US/nested"},
            )

    def test_dep_file_without_dep_target(self):
        with self.assertRaises(SystemExit):
            l10n_stage.main([
                "--locale=de",
                "--manifest=l10n-manifest.json",
                "--merge-tree=merge-dir/de",
                "--dest=stage",
                "--dep-file=de.stage.stamp.pp",
            ])


class TestChromeManifestOrdering(unittest.TestCase):
    def _stage(self, tmp, mode="langpack"):
        root = Path(tmp)
        manifest_path = root / "l10n-manifest.json"
        write_l10n_manifest(_two_section_manifest(), manifest_path)
        merge_tree = root / "merge-dir" / "de" / "app"
        merge_tree.mkdir(parents=True, exist_ok=True)
        for name in ("zulu.properties", "one.properties"):
            (merge_tree / name).write_text(f"# {name}\n", encoding="utf-8")
        dest = root / "stage"
        stage_locale(
            locale="de",
            manifest_path=manifest_path,
            merge_tree=root / "merge-dir" / "de",
            dest_xpi_stage=dest,
            topsrcdir=root / "src",
            topobjdir=root / "obj",
            mode=mode,
        )
        return dest

    def test_every_manifest_is_sorted(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = self._stage(tmp)

            self.assertEqual(
                (dest / "chrome.manifest").read_text(encoding="utf-8").splitlines(),
                ["manifest alpha.manifest", "manifest zeta.manifest"],
            )
            self.assertEqual(
                (dest / "zeta.manifest").read_text(encoding="utf-8").splitlines(),
                [
                    "locale alpha de zeta/locale/de/alpha/",
                    "locale zulu de zeta/locale/de/zulu/",
                ],
            )

    def test_chrome_mode_replaces_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = self._stage(tmp, mode="chrome")
            (dest / "zeta.manifest").write_text(
                "locale zulu fr zeta/locale/fr/zulu/\n", encoding="utf-8"
            )
            (dest / "stale.txt").write_text("stale\n", encoding="utf-8")
            self._stage(tmp, mode="chrome")

            self.assertEqual(
                (dest / "zeta.manifest").read_text(encoding="utf-8").splitlines(),
                [
                    "locale alpha de zeta/locale/de/alpha/",
                    "locale zulu de zeta/locale/de/zulu/",
                ],
            )
            self.assertEqual(
                sorted(p.name for p in dest.parent.iterdir() if p.is_dir()),
                ["merge-dir", "stage"],
            )
            self.assertFalse((dest / "stale.txt").exists())

    def test_chrome_mode_failure_keeps_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = self._stage(tmp, mode="chrome")
            root = Path(tmp)
            (root / "empty").mkdir()

            with self.assertRaises(MissingJarSource):
                stage_locale(
                    locale="de",
                    manifest_path=root / "l10n-manifest.json",
                    merge_tree=root / "empty",
                    dest_xpi_stage=dest,
                    topsrcdir=root / "src",
                    topobjdir=root / "obj",
                    mode="chrome",
                )

            self.assertEqual(
                (dest / "zeta.manifest").read_text(encoding="utf-8").splitlines(),
                [
                    "locale alpha de zeta/locale/de/alpha/",
                    "locale zulu de zeta/locale/de/zulu/",
                ],
            )


class TestMissingJarSource(unittest.TestCase):
    def _stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest_path = root / "l10n-manifest.json"
            write_l10n_manifest(_necko_manifest(), manifest_path)
            merge_tree = root / "merge-dir" / "de"
            merge_tree.mkdir(parents=True)
            stage_locale(
                locale="de",
                manifest_path=manifest_path,
                merge_tree=merge_tree,
                dest_xpi_stage=root / "xpi-stage" / "locale-de",
                topsrcdir=root / "src",
                topobjdir=root / "obj",
            )

    def test_error_names_locale_context_and_resolved_path(self):
        with self.assertRaises(MissingJarSource) as raised:
            self._stage()

        error = raised.exception
        self.assertEqual(error.locale, "de")
        self.assertEqual(error.context_relsrcdir, "netwerk/locales")
        self.assertEqual(error.relsrcdir, "dom/locales")
        self.assertEqual(error.source, "necko.properties")
        self.assertTrue(error.is_locale)
        # A locale entry resolves under the section's relativesrcdir in the
        # merge tree, not under the context it was declared in.
        self.assertTrue(
            error.resolved.endswith("merge-dir/de/dom/necko.properties"),
            error.resolved,
        )


if __name__ == "__main__":
    main()
