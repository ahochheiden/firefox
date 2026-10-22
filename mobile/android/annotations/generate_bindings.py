# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import subprocess
import zlib

import buildconfig
import mozpack.path as mozpath
from mozbuild.util import FileAvoidWrite

GENERATOR_PROJECT = "mobile/android/annotations/generator"
INPUTS = [
    (GENERATOR_PROJECT, ".gradle"),
    ("mobile/android/annotations/src/main/java", ".java"),
    ("mobile/android/geckoview/src/main/java", (".java", ".kt")),
    ("mobile/android/geckoview/src/main/aidl", ".aidl"),
]
HEADER_KINDS = ("Wrappers", "Natives")


def main(class_list_header, *args):
    chunks = int(args[-1])
    class_lists = args[:-1]
    substs = buildconfig.substs
    topsrcdir = buildconfig.topsrcdir
    outdir = mozpath.join(buildconfig.topobjdir, "widget", "android")
    workdir = mozpath.join(outdir, "bindings-work")
    jni_sources = mozpath.join(outdir, "GeneratedJNI")
    jni_headers = mozpath.dirname(mozpath.abspath(class_list_header.name))
    stamp = mozpath.join(workdir, "gradle", "jni.stamp")
    android_jar = substs["ANDROID_JAR"]
    platform_dir = mozpath.dirname(android_jar)

    env = dict(os.environ)
    env["JAVA_HOME"] = mozpath.dirname(mozpath.dirname(substs["JAVA"]))
    env.pop("LD_LIBRARY_PATH", None)
    try:
        subprocess.check_call(
            [
                substs["GRADLE"],
                "--console=plain",
                "--project-dir",
                mozpath.join(topsrcdir, GENERATOR_PROJECT),
                "--project-cache-dir",
                mozpath.join(workdir, "gradle-cache"),
                f"-PandroidJar={android_jar}",
                f"-Paidl={substs['AIDL']}",
                f"-PclassLists={os.pathsep.join(class_lists)}",
                f"-PoutputDir={outdir}",
                f"-PheadersDir={jni_headers}",
                f"-Pstamp={stamp}",
                f"-PworkDir={mozpath.join(workdir, 'gradle')}",
                "generateBindings",
            ],
            env=env,
        )
    except subprocess.CalledProcessError as e:
        return e.returncode

    with open(stamp, encoding="utf-8") as fh:
        generated = sorted(fh.read().split())
    expected_sources = {f"{name}Wrappers.cpp" for name in generated}
    expected_headers = {
        f"{name}{kind}.h" for name in generated for kind in HEADER_KINDS
    }
    expected_headers.add(mozpath.basename(class_list_header.name))
    for name in os.listdir(jni_sources):
        if name.endswith("Wrappers.cpp") and name not in expected_sources:
            os.remove(mozpath.join(jni_sources, name))
    for name in os.listdir(jni_headers):
        if name.endswith(".h") and name not in expected_headers:
            os.remove(mozpath.join(jni_headers, name))

    for index in range(chunks):
        names = [
            n for n in generated if zlib.crc32(n.encode("utf-8")) % chunks == index
        ]
        with FileAvoidWrite(mozpath.join(jni_sources, f"Chunk{index}.cpp")) as fh:
            fh.write("".join(f'#include "{n}Wrappers.cpp"\n' for n in names))
    class_list_header.write("".join(f"// {n}\n" for n in generated))

    deps = {
        android_jar,
        mozpath.join(platform_dir, "framework.aidl"),
        mozpath.join(platform_dir, "data", "api-versions.xml"),
    }
    for root, suffix in INPUTS:
        for dirpath, _, names in os.walk(mozpath.join(topsrcdir, root)):
            deps.add(mozpath.normsep(dirpath))
            deps.update(mozpath.join(dirpath, n) for n in names if n.endswith(suffix))
    return deps
