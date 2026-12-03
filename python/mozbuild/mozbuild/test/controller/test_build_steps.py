# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

import os
import unittest
from unittest import mock

import mozunit

from mozbuild.controller.building import (
    BuildDriver,
    build_step_command,
    group_make_targets,
    select_build_steps,
)

ARTIFACT = {"MOZ_ARTIFACT_BUILDS": True}


class TestSelectBuildSteps(unittest.TestCase):
    def test_select_build_steps_default(self):
        self.assertEqual(select_build_steps(None, ARTIFACT), (["artifact"], None))

    def test_select_build_steps_default_empty(self):
        self.assertEqual(select_build_steps([], ARTIFACT), (["artifact"], None))

    def test_select_build_steps_default_disabled(self):
        self.assertEqual(select_build_steps(None, {}), ([], None))

    def test_select_build_steps_requested(self):
        self.assertEqual(
            select_build_steps(["artifact", "faster"], ARTIFACT),
            (["artifact"], ["faster"]),
        )

    def test_select_build_steps_requested_only(self):
        self.assertEqual(select_build_steps(["artifact"], ARTIFACT), (["artifact"], []))

    def test_select_build_steps_not_requested(self):
        self.assertEqual(select_build_steps(["faster"], ARTIFACT), ([], ["faster"]))

    def test_select_build_steps_automation_step(self):
        self.assertEqual(
            select_build_steps(["upload", "faster"], {"MOZ_UI_LOCALE": "en-US"}),
            (["upload"], ["faster"]),
        )

    def test_select_build_steps_all_automation_step(self):
        self.assertEqual(
            select_build_steps(
                ["upload", "default"], {**ARTIFACT, "MOZ_UI_LOCALE": "en-US"}
            ),
            (["artifact", "upload"], ["default"]),
        )

    def test_select_build_steps_packaging_target(self):
        self.assertEqual(
            select_build_steps(["install"], {"MOZ_UI_LOCALE": "en-US"}),
            (["install"], []),
        )

    def test_select_build_steps_backend_target(self):
        for target in ("package", "package-tests", "stage-package"):
            self.assertEqual(
                select_build_steps([target], {"MOZ_UI_LOCALE": "en-US"}),
                ([], [target]),
            )

    def test_select_build_steps_install_js_standalone(self):
        with self.assertRaisesRegex(ValueError, "mach build mozjs-install"):
            select_build_steps(["install"], {"JS_STANDALONE": True})

    def test_select_build_steps_mozjs_install(self):
        self.assertEqual(
            select_build_steps(["mozjs-install"], {"JS_STANDALONE": True}),
            (["mozjs-install"], ["default"]),
        )

    def test_select_build_steps_mozjs_install_target(self):
        self.assertEqual(
            select_build_steps(["mozjs-install", "export"], {"JS_STANDALONE": True}),
            (["mozjs-install"], ["export"]),
        )

    def test_select_build_steps_mozjs_install_disabled(self):
        with self.assertRaisesRegex(
            ValueError, "Not enabled in this build: mozjs-install"
        ):
            select_build_steps(["mozjs-install"], {})

    def test_select_build_steps_requested_disabled(self):
        with self.assertRaisesRegex(ValueError, "Not enabled in this build: artifact"):
            select_build_steps(["artifact"], {})

    def test_select_build_steps_all(self):
        for target in ("all", "default"):
            self.assertEqual(
                select_build_steps([target], ARTIFACT), (["artifact"], [target])
            )

    def test_select_build_steps_all_disabled(self):
        self.assertEqual(select_build_steps(["default"], {}), ([], ["default"]))

    def test_select_build_steps_directory(self):
        self.assertEqual(
            select_build_steps(["all"], ARTIFACT, "some/dir"), ([], ["all"])
        )

    def test_select_build_steps_fat_aar(self):
        self.assertEqual(
            select_build_steps(
                None, {**ARTIFACT, "MOZ_ANDROID_FAT_AAR_ARCHITECTURES": ["x86_64"]}
            ),
            (["artifact", "android-fat-aar-artifact"], None),
        )

    def test_select_build_steps_fat_aar_disabled(self):
        with self.assertRaisesRegex(
            ValueError, "Not enabled in this build: android-fat-aar-artifact"
        ):
            select_build_steps(["android-fat-aar-artifact"], ARTIFACT)

    def test_select_build_steps_android(self):
        self.assertEqual(
            select_build_steps(None, {"MOZ_BUILD_APP": "mobile/android"}),
            (["android-stage-package", "android-archive-geckoview"], None),
        )

    def test_select_build_steps_android_disabled(self):
        with self.assertRaisesRegex(
            ValueError, "Not enabled in this build: android-archive-geckoview"
        ):
            select_build_steps(
                ["android-archive-geckoview"], {"MOZ_BUILD_APP": "browser"}
            )


class TestGroupMakeTargets(unittest.TestCase):
    PAIRS = [
        (None, "chrome-de"),
        (None, "chrome-fr"),
        ("/obj/dir", "export"),
        ("/obj/dir", None),
    ]

    def test_group_make_targets(self):
        self.assertEqual(group_make_targets(self.PAIRS, False), self.PAIRS)

    def test_group_make_targets_unordered(self):
        self.assertEqual(
            group_make_targets(self.PAIRS, True),
            [
                (None, ["chrome-de", "chrome-fr"]),
                ("/obj/dir", ["export"]),
                ("/obj/dir", []),
            ],
        )


class TestBuildStepCommand(unittest.TestCase):
    def _command(self, substs, verbose=False, step="artifact", environ=None):
        return build_step_command(
            step,
            {"PYTHON3": "python3", **substs},
            environ or {},
            "/src",
            "/obj",
            verbose,
        )

    def test_build_step_command_upload(self):
        self.assertEqual(
            self._command({"MOZ_UI_LOCALE": "de"}, verbose=True, step="upload"),
            ["python3", "-m", "mozbuild.action.package_upload", "--ab-cd=de"],
        )

    def test_build_step_command_check(self):
        self.assertEqual(
            self._command({}, verbose=True, step="check"),
            ["python3", "-m", "mozbuild.action.check_tests"],
        )

    def test_build_step_command_install(self):
        self.assertEqual(
            self._command({"MOZ_UI_LOCALE": "de"}, step="install"),
            [
                "python3",
                "-m",
                "mozbuild.action.package_configured",
                "--mode=install",
                "--ab-cd=de",
            ],
        )

    def test_build_step_command_mozjs_install(self):
        self.assertEqual(
            self._command({}, step="mozjs-install"),
            ["python3", "-m", "mozbuild.action.mozjs_install"],
        )

    def test_build_step_command_package_compare(self):
        self.assertEqual(
            self._command({}, step="package-compare"),
            ["python3", "-m", "mozbuild.action.package_compare"],
        )

    def test_build_step_command_fat_aar(self):
        self.assertEqual(
            self._command(
                {"MOZ_ANDROID_FAT_AAR_ARCHITECTURES": ["armeabi-v7a", "x86_64"]},
                step="android-fat-aar-artifact",
                environ={
                    "MOZ_ANDROID_FAT_AAR_ARMEABI_V7A": "/fetches/arm.zip",
                    "MOZ_ANDROID_FAT_AAR_ARM64_V8A": "/fetches/arm64.zip",
                    "MOZ_ANDROID_FAT_AAR_X86_64": "/fetches/x86_64.zip",
                },
            ),
            [
                "python3",
                "-m",
                "mozbuild.action.fat_aar",
                "--android-architectures",
                "armeabi-v7a",
                "x86_64",
                "--armeabi-v7a",
                "/fetches/arm.zip",
                "--x86-64",
                "/fetches/x86_64.zip",
                "--distdir",
                "/obj/dist/fat-aar",
            ],
        )

    def test_build_step_command_fat_aar_desktop(self):
        self.assertEqual(
            self._command(
                {
                    "MOZ_ANDROID_FAT_AAR_ARCHITECTURES": ["arm64-v8a"],
                    "MOZ_ANDROID_FAT_AAR_DESKTOP_ARCHITECTURES": ["linux-x86-64"],
                },
                verbose=True,
                step="android-fat-aar-artifact",
                environ={
                    "MOZ_ANDROID_FAT_AAR_ARM64_V8A": "/fetches/arm64.zip",
                    "MOZ_ANDROID_FAT_AAR_DESKTOP_LINUX_X86_64": "/fetches/linux.zip",
                },
            ),
            [
                "python3",
                "-m",
                "mozbuild.action.fat_aar",
                "--android-architectures",
                "arm64-v8a",
                "--desktop-architectures",
                "linux-x86-64",
                "--arm64-v8a",
                "/fetches/arm64.zip",
                "--linux-x86-64",
                "/fetches/linux.zip",
                "--distdir",
                "/obj/dist/fat-aar",
                "-v",
            ],
        )

    def test_build_step_command_android_stage_package(self):
        self.assertEqual(
            self._command(
                {"MOZ_UI_LOCALE": "en-US"}, verbose=True, step="android-stage-package"
            ),
            [
                "python3",
                "-m",
                "mozbuild.action.package_configured",
                "--mode=stage",
                "--ab-cd=en-US",
            ],
        )

    def test_build_step_command_android_archive_geckoview(self):
        self.assertEqual(
            self._command({}, verbose=True, step="android-archive-geckoview"),
            ["python3", "/src/mach", "--log-no-times", "android", "archive-geckoview"],
        )

    def test_build_step_command_android_archive_geckoview_automation(self):
        self.assertEqual(
            self._command(
                {}, step="android-archive-geckoview", environ={"MOZ_AUTOMATION": "1"}
            ),
            [
                "python3",
                "/src/mach",
                "--log-no-times",
                "android",
                "archive-geckoview",
                "--no-configuration-cache",
            ],
        )

    def test_build_step_command_artifact(self):
        self.assertEqual(
            self._command({"ENABLE_TESTS": True}),
            ["python3", "/src/mach", "--log-no-times", "artifact", "install"],
        )

    def test_build_step_command_artifact_no_tests(self):
        self.assertEqual(
            self._command({}),
            [
                "python3",
                "/src/mach",
                "--log-no-times",
                "artifact",
                "install",
                "--no-tests",
            ],
        )

    def test_build_step_command_artifact_symbols(self):
        self.assertEqual(
            self._command({"ENABLE_TESTS": True, "MOZ_ARTIFACT_BUILD_SYMBOLS": True}),
            [
                "python3",
                "/src/mach",
                "--log-no-times",
                "artifact",
                "install",
                "--symbols",
            ],
        )

    def test_build_step_command_artifact_symbols_full(self):
        self.assertEqual(
            self._command(
                {"ENABLE_TESTS": True, "MOZ_ARTIFACT_BUILD_SYMBOLS": "full"},
                verbose=True,
            ),
            [
                "python3",
                "/src/mach",
                "--log-no-times",
                "artifact",
                "install",
                "--symbols=full",
                "-v",
            ],
        )

    def test_build_step_command_unknown(self):
        with self.assertRaisesRegex(ValueError, "Unknown build step: faster"):
            self._command({}, step="faster")


class TestRunBuildSteps(unittest.TestCase):
    def test_run_build_steps_env(self):
        driver = mock.Mock(topsrcdir="/src", topobjdir="/obj")
        driver.run_process.return_value = 0
        output = mock.Mock()

        with mock.patch.dict("os.environ", {}, clear=True):
            status = BuildDriver._run_build_steps(
                driver,
                ["android-archive-geckoview"],
                {"PYTHON3": "python3"},
                output,
                False,
                {"FOO": "1"},
            )

        self.assertEqual(status, 0)
        self.assertEqual(
            driver.run_process.call_args,
            mock.call(
                [
                    "python3",
                    "/src/mach",
                    "--log-no-times",
                    "android",
                    "archive-geckoview",
                ],
                cwd="/obj",
                append_env={"FOO": "1", "GRADLE_INVOKED_WITHIN_MACH_BUILD": "1"},
                line_handler=output.on_stdout_line,
                stderr_line_handler=output.on_stderr_line,
                ensure_exit_code=False,
                ignore_children=True,
            ),
        )

    def test_run_build_steps_append_env(self):
        driver = mock.Mock(topsrcdir="/src", topobjdir="/obj")
        driver.run_process.return_value = 0
        with mock.patch.dict(
            os.environ,
            {"MOZ_ANDROID_FAT_AAR_ARM64_V8A": "/fetches/arm64.zip"},
            clear=True,
        ):
            BuildDriver._run_build_steps(
                driver,
                ["android-fat-aar-artifact"],
                {
                    "PYTHON3": "python3",
                    "MOZ_ANDROID_FAT_AAR_ARCHITECTURES": ["arm64-v8a", "x86_64"],
                },
                mock.Mock(),
                False,
                {"MOZ_ANDROID_FAT_AAR_X86_64": "/fetches/x86_64.zip"},
            )

        self.assertEqual(
            driver.run_process.call_args.args[0],
            [
                "python3",
                "-m",
                "mozbuild.action.fat_aar",
                "--android-architectures",
                "arm64-v8a",
                "x86_64",
                "--arm64-v8a",
                "/fetches/arm64.zip",
                "--x86-64",
                "/fetches/x86_64.zip",
                "--distdir",
                "/obj/dist/fat-aar",
            ],
        )

    def _run(self, status):
        driver = mock.Mock(topsrcdir="/src", topobjdir="/obj")
        driver.run_process.return_value = status
        output = mock.Mock()
        result = BuildDriver._run_build_steps(
            driver, ["artifact"], {"PYTHON3": "python3"}, output, False, {}
        )
        return result, [c.args[0] for c in output.on_stdout_line.call_args_list]

    def test_run_build_steps(self):
        self.assertEqual(
            self._run(0),
            (
                0,
                [
                    "BUILDSTATUS TIERS artifact",
                    "BUILDSTATUS TIER_START artifact",
                    "BUILDSTATUS TIER_FINISH artifact",
                ],
            ),
        )

    def test_run_build_steps_failure(self):
        self.assertEqual(
            self._run(2),
            (2, ["BUILDSTATUS TIERS artifact", "BUILDSTATUS TIER_START artifact"]),
        )


class TestRunBuildStepsWithJobserver(unittest.TestCase):
    def _run(self, append_env, makeflags):
        driver = mock.Mock()
        driver._run_build_steps.return_value = 0
        with mock.patch("mozbuild.controller.building.jobserver") as jobserver:
            jobserver.return_value.__enter__.return_value = makeflags
            BuildDriver._run_build_steps_with_jobserver(
                driver, ["check"], {"GMAKE": "make"}, "output", False, append_env, 8
            )
        return driver._run_build_steps.call_args, jobserver

    def test_run_build_steps_with_jobserver(self):
        call, jobserver = self._run({"FOO": "1"}, "-j8 --jobserver-auth=x")
        jobserver.assert_called_once_with(8, "make")
        self.assertEqual(
            call,
            mock.call(
                ["check"],
                {"GMAKE": "make"},
                "output",
                False,
                {"FOO": "1", "MAKEFLAGS": "-j8 --jobserver-auth=x"},
            ),
        )

    def test_run_build_steps_with_inherited_makeflags(self):
        env = {"MAKEFLAGS": "-j8"}
        call, jobserver = self._run(env, None)
        jobserver.assert_not_called()
        self.assertEqual(
            call, mock.call(["check"], {"GMAKE": "make"}, "output", False, env)
        )


if __name__ == "__main__":
    mozunit.main()
