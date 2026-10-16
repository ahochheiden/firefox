# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import tempfile
import unittest
from pathlib import Path

import mozpack.path as mozpath
import mozunit

from mozbuild.action import l10n_listing

_CONFIG = """\
basepath = "."
locales = ["de", "fr"]

[env]
    l = "{l10n_base}/{locale}/"

[[paths]]
    reference = "browser/locales/en-US/**"
    l10n = "{l}browser/**"

[[paths]]
    reference = "browser/fr-only/en-US/**"
    l10n = "{l}fr-only/**"
    locales = ["fr"]
"""


def _write(root, files):
    for path in files:
        os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
        with open(os.path.join(root, path), "w") as fh:
            fh.write(path)


class TestL10nListing(unittest.TestCase):
    def test_l10n_listing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = mozpath.normsep(tmpdir)
            src = f"{tmp}/src"
            l10n = f"{tmp}/l10n"
            _write(
                src,
                [
                    "browser/locales/en-US/browser.ftl",
                    "browser/locales/en-US/menu.ftl",
                    "browser/fr-only/en-US/extra.ftl",
                ],
            )
            with open(f"{src}/l10n.toml", "w") as fh:
                fh.write(_CONFIG)
            _write(
                l10n,
                [
                    "de/browser/browser.ftl",
                    "de/browser/stale.ftl",
                    "de/extensions/spellcheck/hunspell/de.dic",
                ],
            )
            output = f"{tmp}/listing.txt"

            def listing():
                self.assertEqual(
                    l10n_listing.l10n_listing(
                        locale="de",
                        config=f"{src}/l10n.toml",
                        l10n_base=l10n,
                        output=output,
                    ),
                    0,
                )
                with open(output) as fh:
                    return fh.read()

            self.assertEqual(
                listing(),
                "".join(
                    f"{p}\n"
                    for p in [
                        f"{l10n}/de/browser/browser.ftl",
                        f"{l10n}/de/extensions/spellcheck/hunspell/de.dic",
                        f"{src}/browser/locales/en-US/browser.ftl",
                        f"{src}/browser/locales/en-US/menu.ftl",
                        f"{src}/l10n.toml",
                    ]
                ),
            )

            os.utime(output, (1000000000, 1000000000))
            before = listing()
            self.assertEqual(Path(output).stat().st_mtime, 1000000000)

            _write(l10n, ["de/browser/menu.ftl"])
            self.assertEqual(
                listing().splitlines(),
                sorted([*before.splitlines(), f"{l10n}/de/browser/menu.ftl"]),
            )

            os.remove(f"{l10n}/de/browser/menu.ftl")
            self.assertEqual(listing(), before)

    def test_l10n_listing_unnormalized_base(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = mozpath.normsep(tmpdir)
            src = f"{tmp}/src"
            l10n = f"{tmp}/l10n"
            _write(src, ["browser/locales/en-US/browser.ftl"])
            with open(f"{src}/l10n.toml", "w") as fh:
                fh.write(_CONFIG)
            _write(
                l10n,
                [
                    "de/browser/browser.ftl",
                    "de/extensions/spellcheck/hunspell/de.dic",
                ],
            )
            output = f"{tmp}/listing.txt"
            l10n_listing.l10n_listing(
                locale="de",
                config=f"{src}/l10n.toml",
                l10n_base=f"{src}/../l10n",
                output=output,
            )
            with open(output) as fh:
                listed = fh.read().splitlines()
        self.assertEqual(
            [p for p in listed if p.startswith(tmp) and "/de/" in p],
            [
                f"{l10n}/de/browser/browser.ftl",
                f"{l10n}/de/extensions/spellcheck/hunspell/de.dic",
            ],
        )

    def test_l10n_listing_dep_file_without_dep_target(self):
        with self.assertRaises(SystemExit):
            l10n_listing.main([
                "--locale=de",
                "--config=l10n.toml",
                "--l10n-base=l10n",
                "--output=listing.txt",
                "--dep-file=de.merge.stamp.pp",
            ])

    def test_l10n_listing_dep_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = mozpath.normsep(tmpdir)
            src = f"{tmp}/src"
            _write(src, ["browser/locales/en-US/browser.ftl"])
            with open(f"{src}/l10n.toml", "w") as fh:
                fh.write(_CONFIG)
            dep_file = f"{tmp}/deps/de.merge.stamp.pp"

            l10n_listing.l10n_listing(
                locale="de",
                config=f"{src}/l10n.toml",
                l10n_base=f"{tmp}/l10n",
                output=f"{tmp}/listing.txt",
                dep_file=dep_file,
                dep_target="de.merge.stamp",
            )

            deps = f"{src}/browser/locales/en-US/browser.ftl {src}/l10n.toml"
            with open(dep_file) as fh:
                self.assertEqual(fh.read(), f"de.merge.stamp: {deps}\n{deps}:\n")


if __name__ == "__main__":
    mozunit.main()
