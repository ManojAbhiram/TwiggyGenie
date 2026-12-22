"""Release checks use synthetic GitHub responses and local health data."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "deploy/oci/release.py"
spec = importlib.util.spec_from_file_location("oci_release", SCRIPT)
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

SHA = "0123456789abcdef" * 2 + "12345678"
REPO = "ManojAbhiram/TwiggyGenie"
RUN = {
    "id": 42,
    "path": ".github/workflows/checks.yml",
    "head_branch": "main",
    "event": "push",
    "head_sha": SHA,
    "repository": {"full_name": REPO},
    "head_repository": {"full_name": REPO},
    "status": "in_progress",
    "conclusion": None,
}
CHECKS = {"name": "checks", "status": "completed", "conclusion": "success"}
DEPLOY = {"name": "deploy", "status": "in_progress", "conclusion": None}
HEALTH = {"status": "ok", "cities": 6, "release": SHA, "version": "1.0.0"}


class ReleaseTests(unittest.TestCase):
    def test_only_exact_main_ref_is_accepted(self):
        for name in ["refs/heads/main", "refs/heads/feature", "refs/tags/main", ""]:
            with (
                self.subTest(name=name),
                patch.object(
                    release, "output", return_value=f"{SHA}\t{name}"
                ) as command,
            ):
                self.assertEqual(
                    release.target(), SHA if name == "refs/heads/main" else None
                )
                self.assertEqual(command.call_args.args[-1], "refs/heads/main")

    def test_unapproved_run_cannot_build_or_switch(self):
        with (
            patch.object(release.os, "chdir"),
            patch.object(Path, "read_text", return_value="a" * 40),
            patch.object(release, "target", return_value=SHA),
            patch.object(release, "authorization", return_value=None),
            patch.object(release, "build") as build,
            patch.object(release, "switch") as switch,
        ):
            release.main()
            build.assert_not_called()
            switch.assert_not_called()

    def test_only_an_active_deploy_job_can_trigger_a_release(self):
        self.assertIs(release.approved([RUN], [CHECKS, DEPLOY], SHA), True)
        done = {"status": "completed", "conclusion": "success"}
        self.assertIs(
            release.approved([RUN | done], [DEPLOY | done, CHECKS], SHA), False
        )

    def test_invalid_newest_run_never_falls_back_to_prior_success(self):
        older = RUN | {"id": 41, "status": "completed", "conclusion": "success"}
        jobs = [CHECKS, DEPLOY]
        self.assertIs(release.approved([], jobs, SHA), False)
        for changes in (
            {"path": ".github/workflows/other.yml"},
            {"head_branch": "production"},
            {"event": "pull_request"},
            {"head_sha": "a" * 40},
            {"repository": {"full_name": "other/TwiggyGenie"}},
            {"head_repository": {"full_name": "other/TwiggyGenie"}},
            {"status": "queued"},
            {"status": "completed", "conclusion": "failure"},
            {"status": "completed", "conclusion": "cancelled"},
        ):
            with self.subTest(changes=changes):
                runs = [RUN | changes, older]
                self.assertIs(release.approved(runs, jobs, SHA), False)

    def test_both_jobs_required(self):
        for jobs in (
            [],
            [CHECKS],
            [DEPLOY],
            [CHECKS | {"name": "other"}, DEPLOY],
            [CHECKS | {"conclusion": "failure"}, DEPLOY],
            [CHECKS | {"status": "in_progress", "conclusion": None}, DEPLOY],
            [CHECKS, DEPLOY | {"name": "other"}],
            [CHECKS, DEPLOY | {"status": "queued"}],
            [CHECKS, DEPLOY | {"status": "completed", "conclusion": "skipped"}],
            [CHECKS, DEPLOY | {"status": "completed", "conclusion": "failure"}],
        ):
            with self.subTest(jobs=jobs):
                self.assertIs(release.approved([RUN], jobs, SHA), False)

    def test_health_requires_complete_catalogue_and_correct_release(self):
        self.assertIs(release.healthy(HEALTH, SHA), True)
        self.assertIs(release.healthy({}, SHA), False)
        for change in (
            {"status": "starting"},
            {"cities": 5},
            {"cities": "6"},
            {"release": "b" * 40},
            {"release": SHA[:7]},
        ):
            with self.subTest(change=change), patch.dict(HEALTH, change):
                self.assertIs(release.healthy(HEALTH, SHA), False)

    def test_matching_invalid_release_ids_are_rejected(self):
        for sha in ("", SHA[:39], SHA + "0", SHA.upper(), "z" * 40, SHA + "\n"):
            with self.subTest(sha=sha):
                self.assertIs(release.healthy(HEALTH | {"release": sha}, sha), False)


if __name__ == "__main__":
    unittest.main()
