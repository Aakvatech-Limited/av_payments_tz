#!/usr/bin/env python3
"""Audit tracked Frappe packages, standard DocType controllers, JSON, and wheel data."""

import argparse
import ast
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from zipfile import BadZipFile, ZipFile

PACKAGE_DATA_SUFFIXES = {".csv", ".html", ".js", ".json", ".md", ".py", ".txt"}


def tracked_files(root: Path) -> set[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return {Path(name) for name in result.stdout.split("\0") if name}


def package_name(root: Path) -> str:
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return data["project"]["name"].replace("-", "_")


def expected_controller_class(doctype_name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", doctype_name)


def validate_controller(controller: Path, display_path: Path, expected_class: str) -> list[str]:
    try:
        tree = ast.parse(controller.read_text(encoding="utf-8"), filename=str(controller))
    except (OSError, SyntaxError, UnicodeError) as exc:
        return [f"Invalid controller {display_path}: {exc}"]
    matching = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == expected_class]
    if not matching:
        return [f"{display_path} does not define expected class {expected_class}"]
    if not any(
        isinstance(base, ast.Name)
        and base.id == "Document"
        or isinstance(base, ast.Attribute)
        and base.attr == "Document"
        for base in matching[0].bases
    ):
        return [f"{display_path} expected class {expected_class} must inherit Document"]
    return []


def validate_repository(root: Path, tracked: set[Path] | None = None) -> tuple[list[str], str]:
    errors: list[str] = []
    tracked = tracked if tracked is not None else tracked_files(root)
    package = package_name(root)
    package_root = root / package
    modules_file = Path(package) / "modules.txt"
    if modules_file not in tracked:
        errors.append(f"{modules_file} is not tracked")
        return errors, package

    for module in (root / modules_file).read_text(encoding="utf-8").splitlines():
        if not module.strip():
            continue
        module_init = Path(package) / module.lower().replace("-", "_").replace(" ", "_") / "__init__.py"
        if module_init not in tracked:
            errors.append(f"Module {module!r} is missing tracked package {module_init}")

    for json_path in sorted(package_root.rglob("*.json")):
        relative_json = json_path.relative_to(root)
        try:
            exported = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            errors.append(f"Invalid JSON {relative_json}: {exc}")
            continue
        if "/doctype/" not in f"/{relative_json.as_posix()}" or exported.get("doctype") != "DocType":
            continue
        if exported.get("custom"):
            continue
        controller = json_path.with_suffix(".py")
        relative_controller = controller.relative_to(root)
        if relative_controller not in tracked:
            errors.append(f"Standard DocType {exported.get('name')} is missing tracked {relative_controller}")
            continue
        errors.extend(
            validate_controller(
                controller,
                relative_controller,
                expected_controller_class(exported.get("name", "")),
            )
        )
    return errors, package


def validate_wheel(root: Path, package: str, wheel: Path, tracked: set[Path]) -> list[str]:
    errors: list[str] = []
    try:
        with ZipFile(wheel) as archive:
            archived = set(archive.namelist())
    except (OSError, BadZipFile) as exc:
        return [f"Could not read wheel {wheel}: {exc}"]

    required = {
        path.as_posix()
        for path in tracked
        if path.parts
        and path.parts[0] == package
        and path.suffix in PACKAGE_DATA_SUFFIXES
        and "__pycache__" not in path.parts
    }
    missing = sorted(required - archived)
    if missing:
        errors.append("Wheel is missing tracked package files: " + ", ".join(missing))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo_root", type=Path)
    parser.add_argument("--wheel", type=Path)
    args = parser.parse_args()
    root = args.repo_root.resolve()
    try:
        tracked = tracked_files(root)
        errors, package = validate_repository(root, tracked)
        if args.wheel:
            errors.extend(validate_wheel(root, package, args.wheel.resolve(), tracked))
    except (KeyError, OSError, subprocess.CalledProcessError, tomllib.TOMLDecodeError) as exc:
        errors = [f"Could not audit package: {exc}"]
    if errors:
        for error in errors:
            print("FAIL:", error)
        return 1
    print(f"PASS: tracked {package} modules, JSON exports, standard DocType controllers, and wheel data")
    return 0


if __name__ == "__main__":
    sys.exit(main())
