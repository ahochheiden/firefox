# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import mozpack.path as mozpath
from moz.l10n.paths import L10nConfigPaths

from mozbuild.makeutil import write_dep_makefile
from mozbuild.util import FileAvoidWrite


def l10n_listing(
    locale: str,
    config: str,
    l10n_base: str,
    output: str,
    dep_file: str | None = None,
    dep_target: str | None = None,
) -> int:
    paths = L10nConfigPaths(config)
    paths.base = l10n_base
    paths.locales = None

    listed = set(paths.config_paths())
    for (ref, target), locales in paths.all().items():
        if locales and locale not in locales:
            continue
        listed.add(ref)
        l10n_path = target.format(locale=locale)
        if Path(l10n_path).is_file():
            listed.add(l10n_path)

    hunspell = Path(
        mozpath.normpath(
            mozpath.join(l10n_base, locale, "extensions", "spellcheck", "hunspell")
        )
    )
    if hunspell.is_dir():
        listed.update(str(p) for p in hunspell.iterdir() if p.is_file())

    listed = sorted(mozpath.normsep(p) for p in listed)
    with FileAvoidWrite(output) as fh:
        fh.write("".join(f"{p}\n" for p in listed))
    if dep_file:
        with FileAvoidWrite(dep_file) as fh:
            write_dep_makefile(fh, dep_target, listed)
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="List the files the l10n merge of one locale can read."
    )
    parser.add_argument("--locale", required=True, help="The ab_cd locale code")
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the app's l10n.toml (e.g. browser/locales/l10n.toml)",
    )
    parser.add_argument(
        "--l10n-base",
        required=True,
        help="L10NBASEDIR (the locale source repo)",
    )
    parser.add_argument("--output", required=True, help="Listing file to write")
    parser.add_argument(
        "--dep-file", help="Make dependency file listing the same files"
    )
    parser.add_argument(
        "--dep-target", help="Make target to use in the dependency file"
    )
    args = parser.parse_args(argv)
    if bool(args.dep_file) != bool(args.dep_target):
        parser.error("--dep-file and --dep-target must be passed together")

    return l10n_listing(
        locale=args.locale,
        config=args.config,
        l10n_base=args.l10n_base,
        output=args.output,
        dep_file=args.dep_file,
        dep_target=args.dep_target,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
