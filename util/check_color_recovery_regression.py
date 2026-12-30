"""Prove the recovery tests reject a driver with the recovery guard removed."""

import ast
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

CONTRACTS = (
    "test_complete_request_recovers_all_computable_packed_fields",
    "test_real_device_profiles_recover_without_overwriting_white_settings",
    "test_ha_service_recovers_and_publishes_device_reports",
)


def remove_recovery_guard(source):
    tree = ast.parse(source)
    light = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name == "TuyaLocalLight"
    )
    turn_on = next(
        node
        for node in light.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "async_turn_on"
    )
    guards = [
        node
        for node in ast.walk(turn_on)
        if isinstance(node, ast.If)
        and isinstance(node.test, ast.UnaryOp)
        and isinstance(node.test.op, ast.Not)
        and isinstance(node.test.operand, ast.Name)
        and node.test.operand.id == "current"
    ]
    if len(guards) != 1:
        raise ValueError("Expected one recovery guard; review the changed driver.")
    guard = guards[0]
    lines = source.splitlines(keepends=True)
    del lines[guard.lineno - 1 : guard.end_lineno]
    mutated = "".join(lines)
    compile(mutated, "light.py", "exec")
    return mutated


def main():
    root = Path(__file__).resolve().parents[1]
    driver = root / "custom_components" / "tuya_local" / "light.py"
    original = driver.read_bytes()
    mutated = remove_recovery_guard(original.decode()).encode()
    with tempfile.TemporaryDirectory() as directory:
        report = Path(directory) / "negative-control.xml"
        driver.write_bytes(mutated)
        try:
            result = subprocess.run(  # noqa: S603 - fixed pytest arguments, no shell
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    *[
                        f"tests/test_light_color_recovery.py::{name}"
                        for name in CONTRACTS
                    ],
                    "-q",
                    "--tb=short",
                    f"--junit-xml={report}",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
        finally:
            if driver.read_bytes() != mutated:
                raise RuntimeError(
                    "Driver changed during negative control; refusing to overwrite it."
                )
            driver.write_bytes(original)
        if result.returncode != 1 or not report.is_file():
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            raise RuntimeError("Negative control did not produce assertion failures.")
        cases = ET.parse(report).findall(".//testcase")  # noqa: S314 - local pytest report
        if (
            not cases
            or any(case.find("failure") is None for case in cases)
            or any(case.find("error") is not None for case in cases)
            or not all(
                any(case.attrib["name"].startswith(name + "[") for case in cases)
                for name in CONTRACTS
            )
        ):
            print(result.stdout)
            print(result.stderr, file=sys.stderr)
            raise RuntimeError("Each selected recovery contract must fail, not error.")
        print(
            f"Negative control: {len(cases)} expected failures across packed fields, "
            "real profiles and HA services. Original driver restored."
        )


if __name__ == "__main__":
    main()
