import hashlib
import json
import subprocess

import pytest

from util.build_color_release import PROFILES, assert_patch_only, build
from util.merge_color_release import git, merge

STOCK = """class TuyaLocalLight:
    async def async_turn_on(self):
        current = self._unpacked_rgbhsv
        if current:
            self.write(current)
"""
PATCHED = """from homeassistant.exceptions import HomeAssistantError
class TuyaLocalLight:
    async def async_turn_on(self):
        current = self._unpacked_rgbhsv
        if not current:
            raise HomeAssistantError("recover")
        if current:
            self.write(current)
"""


def test_receipt_requires_only_the_recovery_delta():
    assert_patch_only(STOCK, PATCHED)
    with pytest.raises(ValueError, match="beyond"):
        assert_patch_only(
            STOCK, PATCHED.replace("self.write(current)", "self.write(1)")
        )


def test_receipt_rejects_removed_or_duplicate_recovery():
    with pytest.raises(ValueError, match="one recovery"):
        assert_patch_only(STOCK, STOCK)
    with pytest.raises(ValueError, match="one recovery"):
        assert_patch_only(
            STOCK,
            PATCHED.replace(
                "if current:",
                'if not current:\n            raise ValueError("other")\n        if current:',
            ),
        )


def test_build_qualifies_a_future_release_from_real_git_history(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def git(*arguments):
        return (
            subprocess.check_output(  # noqa: S603 - disposable test repository
                ["git", *arguments],  # noqa: S607 - fixed git executable
                cwd=tmp_path,
            )
            .decode()
            .strip()
        )

    git("init", "-q")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "core.autocrlf", "false")
    root = tmp_path / "custom_components" / "tuya_local"
    (root / "devices").mkdir(parents=True)
    (root / "manifest.json").write_text(
        '{"domain":"tuya_local","version":"2027.1.0"}', encoding="utf-8"
    )
    (root / "light.py").write_text(STOCK, encoding="utf-8", newline="\n")
    (root / "device.py").write_text("UPDATED = True\n", encoding="utf-8", newline="\n")
    for name in PROFILES:
        (root / "devices" / name).write_text(
            "name: Fixture\n", encoding="utf-8", newline="\n"
        )
    git("add", ".")
    git("commit", "-qm", "Future upstream release")
    upstream = git("rev-parse", "HEAD")
    (root / "light.py").write_text(PATCHED, encoding="utf-8", newline="\n")
    git("add", ".")
    git("commit", "-qm", "Recovery guard")
    build("2027.1.0", upstream, tmp_path / "receipt")
    receipt = json.loads(
        (tmp_path / "receipt" / "qualification.json").read_text(encoding="utf-8")
    )
    assert receipt["upstream_sha"] == upstream
    assert receipt["candidate_sha"] == git("rev-parse", "HEAD")
    assert receipt["gateway_sha256"] == hashlib.sha256(b"UPDATED = True\n").hexdigest()
    (root / "device.py").write_text(
        "UNREVIEWED = True\n", encoding="utf-8", newline="\n"
    )
    git("add", ".")
    git("commit", "-qm", "Unreviewed production change")
    with pytest.raises(ValueError, match="Only the color driver"):
        build("2027.1.0", upstream, tmp_path / "rejected")


@pytest.mark.parametrize("driver_conflict", [False, True])
def test_merge_keeps_fork_ci_but_reports_other_conflicts(
    tmp_path, monkeypatch, driver_conflict
):
    monkeypatch.chdir(tmp_path)
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    driver = tmp_path / "light.py"

    def commit(message, **files):
        for name, text in files.items():
            path = driver if name == "light" else workflows / f"{name}.yml"
            path.write_text(text, encoding="utf-8", newline="\n")
        git("add", ".")
        git("commit", "-qm", message)
        return git("rev-parse", "HEAD").stdout.strip()

    git("init", "-q", "-b", "fork")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "core.autocrlf", "false")
    commit("Base", light="base\n", label="base\n")
    git("switch", "-qc", "upstream")
    upstream = commit("Release", light="upstream\n", label="upstream\n", added="new\n")
    git("switch", "-q", "fork")
    fork_files = {"label": "fork\n", "release": "fork\n"}
    if driver_conflict:
        fork_files["light"] = "fork\n"
    commit("Fork", **fork_files)

    assert merge(upstream) == (["light.py"] if driver_conflict else [])
    assert {path.name: path.read_text() for path in workflows.iterdir()} == {
        "label.yml": "fork\n",
        "release.yml": "fork\n",
    }
    if not driver_conflict:
        assert driver.read_text() == "upstream\n"
        git("commit", "-qm", "Merge")
        assert git("merge-base", "HEAD", upstream).stdout.strip() == upstream
