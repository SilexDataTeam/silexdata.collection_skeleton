# SPDX-FileCopyrightText: Silex Data Solutions
# SPDX-License-Identifier: Apache-2.0
"""Collection dependencies installed beside the checkout for ansible-test and docs."""

import os
import stat
import subprocess

import pytest
import yaml
from conftest import WORKFLOWS

STEPS = [
    ("reusable-coverage.yml", "coverage"),
    ("reusable-docs.yml", "docs"),
]


def fake_ansible_galaxy(tmp_path):
    """Put an ansible-galaxy on PATH that records its arguments instead of installing."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "ansible-galaxy.args"
    script = bin_dir / "ansible-galaxy"
    script.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{log}"\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}, log


def collection(tmp_path, dependencies):
    root = tmp_path / "ansible_collections" / "silexdata" / "example"
    root.mkdir(parents=True)
    (root / "galaxy.yml").write_text(
        f"---\nnamespace: silexdata\nname: example\ndependencies: {dependencies}\n"
    )
    return root


@pytest.mark.parametrize(("workflow", "job"), STEPS)
@pytest.mark.parametrize("dependencies", ["{}", "", "null"])
def test_no_dependencies_installs_nothing(step, tmp_path, workflow, job, dependencies):
    runner, log = fake_ansible_galaxy(tmp_path)
    result = step(
        workflow,
        job,
        "collection-deps",
        {},
        cwd=collection(tmp_path, dependencies),
        runner=runner,
    )
    assert result.returncode == 0, result.stdout
    assert "no collection dependencies" in result.stdout
    assert not log.exists()


@pytest.mark.parametrize(("workflow", "job"), STEPS)
def test_dependencies_install_into_the_checkouts_collection_tree(
    step, tmp_path, workflow, job
):
    runner, log = fake_ansible_galaxy(tmp_path)
    result = step(
        workflow,
        job,
        "collection-deps",
        {},
        cwd=collection(tmp_path, "{ansible.hub: '>=1.1.0', community.general: '*'}"),
        runner=runner,
    )
    assert result.returncode == 0, result.stdout
    # -p ../../.. from the collection root is the directory holding
    # ansible_collections/, so ansible-galaxy installs beside the checkout.
    assert log.read_text().splitlines() == [
        "collection",
        "install",
        "-p",
        "../../..",
        "ansible.hub:>=1.1.0",
        "community.general",
    ]


def run_nox_pre_test_cmd(tmp_path, dependencies, runner):
    """Run reusable-nox.yml's pre-test-cmd for the extra job, as its runner would."""
    workflow = yaml.safe_load((WORKFLOWS / "reusable-nox.yml").read_text())
    script = tmp_path / "pre-test-cmd.sh"
    script.write_text(workflow["jobs"]["extra"]["with"]["pre-test-cmd"])
    github_env = tmp_path / "github.env"
    github_env.write_text("")
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    result = subprocess.run(
        ["bash", "-e", str(script)],
        cwd=collection(tmp_path, dependencies),
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "RUNNER_TEMP": str(temp),
            "GITHUB_ENV": str(github_env),
            **runner,
        },
        capture_output=True,
        text=True,
    )
    return result, github_env.read_text(), temp


@pytest.mark.parametrize("dependencies", ["{}", "", "null"])
def test_nox_no_dependencies_installs_nothing(tmp_path, dependencies):
    runner, log = fake_ansible_galaxy(tmp_path)
    result, github_env, _temp = run_nox_pre_test_cmd(tmp_path, dependencies, runner)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no collection dependencies" in result.stdout
    assert not log.exists()
    assert github_env == ""


def test_nox_dependencies_install_outside_the_checkout(tmp_path):
    runner, log = fake_ansible_galaxy(tmp_path)
    result, github_env, temp = run_nox_pre_test_cmd(
        tmp_path, "{ansible.hub: '>=1.1.0', community.general: '*'}", runner
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # Outside the git checkout, so antsibull-docs copies their files; and
    # named in ANSIBLE_COLLECTIONS_PATH, so antsibull-nox uses them.
    assert log.read_text().splitlines() == [
        "collection",
        "install",
        "-p",
        str(temp / "collection-deps"),
        "ansible.hub:>=1.1.0",
        "community.general",
    ]
    assert github_env == f"ANSIBLE_COLLECTIONS_PATH={temp / 'collection-deps'}\n"


TEMP_STEPS = [
    ("reusable-lint.yml", "pre-commit"),
    ("reusable-release.yml", "changelog"),
]


def run_temp_step(step, tmp_path, workflow, job, dependencies):
    """Run a job's install step, which installs under RUNNER_TEMP, from the checkout's root."""
    runner, log = fake_ansible_galaxy(tmp_path)
    github_env = tmp_path / "github.env"
    github_env.write_text("")
    temp = tmp_path / "runner-temp"
    temp.mkdir()
    result = step(
        workflow,
        job,
        "collection-deps",
        {},
        cwd=collection(tmp_path, dependencies),
        runner={**runner, "RUNNER_TEMP": str(temp), "GITHUB_ENV": str(github_env)},
    )
    return result, log, github_env.read_text(), temp


@pytest.mark.parametrize(("workflow", "job"), TEMP_STEPS)
@pytest.mark.parametrize("dependencies", ["{}", "", "null"])
def test_temp_no_dependencies_installs_nothing(step, tmp_path, workflow, job, dependencies):
    result, log, github_env, _temp = run_temp_step(step, tmp_path, workflow, job, dependencies)
    assert result.returncode == 0, result.stdout
    assert "no collection dependencies" in result.stdout
    assert not log.exists()
    assert github_env == ""


@pytest.mark.parametrize(("workflow", "job"), TEMP_STEPS)
def test_temp_dependencies_install_outside_the_checkout(step, tmp_path, workflow, job):
    result, log, github_env, temp = run_temp_step(
        step, tmp_path, workflow, job, "{ansible.hub: '>=1.1.0', community.general: '*'}"
    )
    assert result.returncode == 0, result.stdout
    # Outside the git checkout, so antsibull-docs copies their files and a
    # release commit cannot include them; named in ANSIBLE_COLLECTIONS_PATH,
    # so ansible-doc finds them.
    assert log.read_text().splitlines() == [
        "collection",
        "install",
        "-p",
        str(temp / "collection-deps"),
        "ansible.hub:>=1.1.0",
        "community.general",
    ]
    assert github_env == f"ANSIBLE_COLLECTIONS_PATH={temp / 'collection-deps'}\n"
