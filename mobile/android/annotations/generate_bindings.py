# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import subprocess

import buildconfig
import mozpack.path as mozpath

GENERATOR_PROJECT = "mobile/android/annotations/generator"
INPUTS = [
    (GENERATOR_PROJECT, ".gradle"),
    ("mobile/android/annotations/src/main/java", ".java"),
    ("mobile/android/geckoview/src/main/java", (".java", ".kt")),
    ("mobile/android/geckoview/src/main/aidl", ".aidl"),
]


def main(dummy_output_file, *class_lists):
    substs = buildconfig.substs
    topsrcdir = buildconfig.topsrcdir
    outdir = mozpath.join(buildconfig.topobjdir, "widget", "android")
    workdir = mozpath.join(outdir, "bindings-work")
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
                f"-PworkDir={mozpath.join(workdir, 'gradle')}",
                "generateBindings",
            ],
            env=env,
        )
    except subprocess.CalledProcessError as e:
        return e.returncode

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
