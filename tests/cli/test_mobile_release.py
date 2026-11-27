"""The mobile release workflow is release-only and the EAS profiles parse (Spec 30 section 8.1)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "mobile-release.yml"
EAS = ROOT / "apps" / "mobile" / "eas.json"


def _workflow() -> dict[str, object]:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_the_mobile_release_runs_only_for_a_release_or_a_mobile_tag() -> None:
    data = _workflow()
    triggers = data["on"]
    assert isinstance(triggers, dict)
    assert set(triggers) == {"release", "push"}
    assert triggers["release"] == {"types": ["published"]}
    assert triggers["push"] == {"tags": ["mobile-v*"]}
    assert "pull_request" not in triggers
    assert "branches" not in triggers["push"]


def test_the_mobile_release_builds_and_attaches_the_three_artifacts() -> None:
    data = _workflow()
    jobs = data["jobs"]
    assert {"build", "attach"} <= set(jobs)

    matrix = jobs["build"]["strategy"]["matrix"]["include"]
    profiles = {row["name"]: (row["platform"], row["profile"]) for row in matrix}
    assert profiles == {
        "android-apk": ("android", "android-apk"),
        "android-aab": ("android", "android-aab"),
        "ios": ("ios", "ios"),
    }

    text = WORKFLOW.read_text(encoding="utf-8")
    assert "eas build" in text
    assert "--non-interactive" in text
    assert "--wait" in text
    assert "actions/upload-artifact" in text
    assert "gh release upload" in text
    assert "${{ secrets.EXPO_TOKEN }}" in text
    assert "pull_request" not in text
    assert re.search(r"npm install --global eas-cli@\d+\.\d+\.\d+\n", text)


def test_the_attach_job_reads_the_tag_from_the_environment() -> None:
    steps = _workflow()["jobs"]["attach"]["steps"]
    upload = next(step for step in steps if "gh release upload" in step.get("run", ""))
    assert upload["env"]["RELEASE_TAG"] == "${{ github.event.release.tag_name || github.ref_name }}"
    assert 'tag="$RELEASE_TAG"' in upload["run"]
    assert "${{" not in upload["run"]


def test_the_eas_profiles_are_secret_free_and_match_the_workflow() -> None:
    data = json.loads(EAS.read_text(encoding="utf-8"))
    build = data["build"]
    assert build["android-apk"]["android"]["buildType"] == "apk"
    assert build["android-aab"]["android"]["buildType"] == "app-bundle"
    assert build["android-apk"]["distribution"] == "internal"
    assert "ios" in build
    text = EAS.read_text(encoding="utf-8")
    for secret in ("token", "password", "secret", "key"):
        assert secret not in text.lower()
