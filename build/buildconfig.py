# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os

import mozpack.path as mozpath


def _find_topobjdir():
    path = os.path.realpath(os.getcwd())
    while True:
        if os.path.isfile(os.path.join(path, "mozinfo.json")):
            return mozpath.normsep(path)
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


topsrcdir = mozpath.realpath(mozpath.dirname(mozpath.dirname(__file__)))
topobjdir = _find_topobjdir()
if topobjdir is None or topobjdir == topsrcdir:
    from mozbuild.base import MozbuildObject

    config = MozbuildObject.from_environment()
    topsrcdir = config.topsrcdir
    topobjdir = config.topobjdir

_topobjdir = topobjdir


def __getattr__(name):
    if name == "config":
        from mozbuild.base import MozbuildObject

        value = MozbuildObject.from_environment(cwd=_topobjdir)
    elif name == "partial_config":
        from mozbuild.backend.configenvironment import PartialConfigEnvironment

        value = PartialConfigEnvironment(_topobjdir)
    elif name in ("defines", "substs", "get_dependencies"):
        partial = globals().get("partial_config") or __getattr__("partial_config")
        value = getattr(partial, name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value
