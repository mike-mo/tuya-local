"""Merge an upstream release into the maintained fork, or stop on a real conflict.

Uses only the standard library: it runs before the test environment exists.
"""

import subprocess
import sys

WORKFLOWS = ".github/workflows"


def git(*args, check=True):
    return subprocess.run(  # noqa: S603 - fixed git commands
        ["git", *args],  # noqa: S607
        check=check,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def merge(upstream_sha):
    """Stage the merge, keeping the fork's own CI. Return other conflicts."""
    if git("merge-base", "--is-ancestor", upstream_sha, "HEAD", check=False).returncode:
        result = git("merge", "--no-commit", "--no-ff", upstream_sha, check=False)
        merging = git("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False)
        if merging.returncode:
            raise RuntimeError(f"Merge did not start: {result.stderr.strip()}")
    # Upstream CI never reaches Home Assistant, and the Actions token cannot push
    # workflow edits, so the fork's workflow directory always wins as a whole.
    git("rm", "-rqf", "--ignore-unmatch", "--", WORKFLOWS)
    git("checkout", "HEAD", "--", WORKFLOWS)
    return git("diff", "--name-only", "--diff-filter=U").stdout.splitlines()


if __name__ == "__main__":
    conflicts = merge(sys.argv[1])
    if conflicts:
        print(
            "::error title=Merge conflict::Needs a manual merge: "
            + ", ".join(conflicts)
        )
        sys.exit(1)
