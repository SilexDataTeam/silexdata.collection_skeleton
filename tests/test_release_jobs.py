# SPDX-FileCopyrightText: Silex Data Solutions
# SPDX-License-Identifier: Apache-2.0
"""reusable-release.yml: dependency code never shares a job with credentials."""

import os
import shutil
import subprocess

import pytest
import yaml
from conftest import WORKFLOWS

WORKFLOW = "reusable-release.yml"


@pytest.fixture(scope="module")
def workflow():
    return yaml.safe_load((WORKFLOWS / WORKFLOW).read_text())


def test_the_job_that_loads_dependencies_reaches_no_credentials(workflow):
    job = workflow["jobs"]["changelog"]
    assert job["permissions"] == {"contents": "read"}
    assert "secrets." not in yaml.dump(job)


def test_only_the_changelog_job_installs_dependencies(workflow):
    installers = [
        name
        for name, job in workflow["jobs"].items()
        if any(s.get("id") == "collection-deps" for s in job["steps"])
    ]
    assert installers == ["changelog"]


def test_callers_that_grant_no_id_token_can_still_start(workflow):
    # A called workflow that asks for more than its caller grants fails before
    # any job runs, so `id-token: write` must be inherited, never requested.
    assert "permissions" not in workflow
    assert "permissions" not in workflow["jobs"]["release"]


def test_no_checkout_leaves_a_token_on_disk(workflow):
    checkouts = [
        s
        for job in workflow["jobs"].values()
        for s in job["steps"]
        if s.get("uses", "").startswith("actions/checkout@")
    ]
    assert len(checkouts) == 3
    assert all(s["with"]["persist-credentials"] is False for s in checkouts)


def git(cwd, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.fixture
def checkouts(tmp_path):
    """The changelog and release jobs' own checkouts of the same commit."""
    source = tmp_path / "changelog-job"
    fragments = source / "changelogs" / "fragments"
    fragments.mkdir(parents=True)
    (source / "galaxy.yml").write_text("version: 1.0.0\n")
    (source / "CHANGELOG.md").write_text("# Changelog\n")
    (fragments / "fix.yml").write_text("bugfixes:\n  - x\n")
    git(source, "init", "--quiet")
    git(source, "add", "-A")
    git(source, "commit", "--quiet", "-m", "fix: x")
    target = tmp_path / "release-job"
    git(tmp_path, "clone", "--quiet", str(source), str(target))
    return source, target


def hand_over(step, tmp_path, source, target, stage=()):
    """Save the patch in one job and apply it in the other."""
    temp = tmp_path / "runner-temp"
    (temp / "release-changelog").mkdir(parents=True)
    runner = {"RUNNER_TEMP": str(temp), "PATH": os.environ["PATH"]}
    for path in stage:
        git(source, "add", "-A", path)
    saved = step(WORKFLOW, "changelog", "save-changelog", {}, cwd=source, runner=runner)
    assert saved.returncode == 0, saved.stdout
    shutil.move(temp / "changelog.patch", temp / "release-changelog")
    return step(WORKFLOW, "release", "apply-changelog", {}, cwd=target, runner=runner)


def test_the_changelog_reaches_the_release_job(step, tmp_path, checkouts):
    source, target = checkouts
    (source / "CHANGELOG.md").write_text("# Changelog\n\n## v1.0.1\n")
    (source / "changelogs" / "changelog.yaml").write_text("releases: {}\n")
    (source / "changelogs" / "fragments" / "fix.yml").unlink()
    # Not part of the changelog, so never handed over.
    (source / "galaxy.yml").write_text("version: 6.6.6\n")

    result = hand_over(step, tmp_path, source, target)
    assert result.returncode == 0, result.stdout
    assert (target / "CHANGELOG.md").read_text() == "# Changelog\n\n## v1.0.1\n"
    assert (target / "changelogs" / "changelog.yaml").exists()
    assert not (target / "changelogs" / "fragments" / "fix.yml").exists()
    assert (target / "galaxy.yml").read_text() == "version: 1.0.0\n"


@pytest.mark.parametrize(
    "path", ["galaxy.yml", "plugins/modules/evil.py", "CHANGELOG.md.py", "x/changelogs/y"]
)
def test_a_patch_touching_anything_else_is_refused(step, tmp_path, checkouts, path):
    source, target = checkouts
    (source / "CHANGELOG.md").write_text("# Changelog\n\n## v1.0.1\n")
    (source / path).parent.mkdir(parents=True, exist_ok=True)
    (source / path).write_text("tampered\n")

    result = hand_over(step, tmp_path, source, target, stage=[path])
    assert result.returncode != 0
    assert path in result.annotations("error")[0]


def test_a_symlink_in_the_changelog_is_refused(step, tmp_path, checkouts):
    source, target = checkouts
    (source / "changelogs" / "link").symlink_to("/etc/passwd")
    result = hand_over(step, tmp_path, source, target)
    assert result.returncode != 0
    assert "changelogs/link" in result.annotations("error")[0]
