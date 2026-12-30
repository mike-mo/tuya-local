"""Build a repair receipt only for the exact tested, single-patch integration."""

import ast
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

from util.check_color_recovery_regression import remove_recovery_guard

PROFILES = (
    "zigbee_smart_bulb.yaml",
    "rgbcw_lightbulb.yaml",
    "positivo_remote_control.yaml",
    "sunbeam_dual_bedwarmer.yaml",
)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(files):
    return digest(
        "".join(f"{digest(data)}  {name}\n" for name, data in files).encode("utf-8")
    )


def assert_patch_only(stock, patched):
    recovered = ast.parse(remove_recovery_guard(patched))
    upstream = ast.parse(stock)
    upstream_imports = {
        alias.name
        for node in upstream.body
        if isinstance(node, ast.ImportFrom)
        and node.module == "homeassistant.exceptions"
        for alias in node.names
    }
    for node in list(recovered.body):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module == "homeassistant.exceptions"
        ):
            node.names = [
                alias
                for alias in node.names
                if alias.name != "HomeAssistantError" or alias.name in upstream_imports
            ]
            if not node.names:
                recovered.body.remove(node)
    if ast.dump(recovered) != ast.dump(upstream):
        raise ValueError("The driver differs from upstream beyond the recovery guard.")


def git(*args):
    return subprocess.check_output(["git", *args])  # noqa: S603,S607 - fixed git commands


def build(tag, upstream_sha, directory):
    if not re.fullmatch(r"\d{4}\.(?:[1-9]|1[0-2])\.\d+", tag):
        raise ValueError("Expected a stable year.month.patch release tag.")
    if not re.fullmatch(r"[a-f0-9]{40}", upstream_sha):
        raise ValueError("Expected the resolved upstream commit SHA.")
    root = Path("custom_components/tuya_local")
    if any(path.is_symlink() for path in root.rglob("*")):
        raise ValueError("Symlinks are not supported in the integration.")
    changed = (
        git("diff", "--name-only", upstream_sha, "HEAD", "--", str(root))
        .decode()
        .splitlines()
    )
    if changed != ["custom_components/tuya_local/light.py"]:
        raise ValueError("Only the color driver may differ from the selected release.")
    stock = git("show", f"{upstream_sha}:custom_components/tuya_local/light.py")
    patched = (root / "light.py").read_bytes()
    assert_patch_only(stock.decode("utf-8"), patched.decode("utf-8"))
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("domain") != "tuya_local" or manifest.get("version") != tag:
        raise ValueError(
            "The integration manifest does not match the requested release."
        )
    del manifest["version"]
    receipt = {
        "schema": 1,
        "tag": tag,
        "upstream_sha": upstream_sha,
        "candidate_sha": git("rev-parse", "HEAD").decode().strip(),
        "original_sha256": digest(stock),
        "patched_sha256": digest(patched),
        "gateway_sha256": digest((root / "device.py").read_bytes()),
        "runtime_sha256": fingerprint(
            (f"./{path.relative_to(root).as_posix()}", path.read_bytes())
            for path in sorted(root.rglob("*.py"))
            if path != root / "light.py"
        ),
        "manifest_sha256": digest(
            (
                json.dumps(
                    manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
                + "\n"
            ).encode("utf-8")
        ),
        "profiles_sha256": fingerprint(
            (f"devices/{name}", (root / "devices" / name).read_bytes())
            for name in PROFILES
        ),
    }
    directory.mkdir(exist_ok=False)
    (directory / "qualification.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    (directory / "light.py").write_bytes(patched)


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2], Path(sys.argv[3]))
