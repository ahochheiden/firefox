# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import re

from mozpack import path as mozpath

from xpidl import xpidl

HEADER = """\
/*
 * DO NOT EDIT.  THIS FILE IS GENERATED FROM $SRCDIR/{relpath}
 */

package {package};

public final class {name} {{
  private {name}() {{}}

"""

OUTPUT_RE = re.compile(r"^(?:.*/)?src/[^/]+/java/(.+)/([^/]+)\.java$")


def iter_constants(iface):
    while True:
        for member in iface.members:
            if isinstance(member, xpidl.ConstMember):
                yield member.name, member.getValue()
            elif isinstance(member, xpidl.CEnum):
                for variant in member.variants:
                    yield variant.name, variant.getValue()
        if not iface.base:
            return
        iface = iface.idl.getName(xpidl.TypeId(iface.base), iface.location)


def print_java_constants(iface, package, relpath, fd):
    fd.write(HEADER.format(relpath=relpath, package=package, name=iface.name))
    written = set()
    for name, value in iter_constants(iface):
        if name in written:
            continue
        written.add(name)
        if value > 2**31 - 1:
            fd.write(f"  public static final long {name} = {value}L;\n")
        else:
            fd.write(f"  public static final int {name} = {value};\n")
    fd.write("}\n")


def write_java(fd, idl_path, topsrcdir, include_dirs):
    match = OUTPUT_RE.match(mozpath.normsep(fd.name))
    if not match:
        raise Exception(f"{fd.name} is not a .java file in a package under src/*/java")
    package = match.group(1).replace("/", ".")
    name = match.group(2)

    parser = xpidl.IDLParser()
    with open(idl_path, encoding="utf-8") as fh:
        idl = parser.parse(fh.read(), filename=idl_path)
    incdirs = [mozpath.dirname(idl_path), mozpath.join(topsrcdir, "xpcom", "base")]
    incdirs += [mozpath.join(topsrcdir, d) for d in include_dirs]
    idl.resolve(incdirs, parser, {})

    for p in idl.productions:
        if isinstance(p, xpidl.Interface) and p.name == name:
            relpath = mozpath.relpath(idl_path, topsrcdir)
            print_java_constants(p, package, relpath, fd)
            return {mozpath.normsep(d) for d in idl.deps}
    raise Exception(f"{idl_path} has no interface {name}")


def generate(fd, idl_path, *include_dirs):
    import buildconfig

    return write_java(fd, idl_path, buildconfig.topsrcdir, include_dirs)
