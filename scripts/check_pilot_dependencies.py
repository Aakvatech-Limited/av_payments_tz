#!/usr/bin/env python3
"""Validate Frappe/Pilot dependencies and the optional v16 patch manifest."""

import argparse
import ast
import configparser
import sys
import tomllib
from pathlib import Path

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version


def validate_patch_manifest(root: Path, package: str) -> list[str]:
    relative_path = Path(package) / "patches.txt"
    parser = configparser.ConfigParser(allow_no_value=True, delimiters="\n")
    parser.optionxform = str
    try:
        with (root / relative_path).open(encoding="utf-8") as manifest:
            parser.read_file(manifest)
    except (OSError, UnicodeError, configparser.Error) as exc:
        return [f"Could not read {relative_path}: {exc}"]

    required = ("pre_model_sync", "post_model_sync")
    missing = [f"[{name}]" for name in required if not parser.has_section(name)]
    if missing:
        return [f"{relative_path} is missing required sections: {', '.join(missing)}"]
    if parser.sections()[:2] != list(required):
        return [f"{relative_path} must declare [pre_model_sync] before [post_model_sync]"]
    return []


def literal_required_apps(hooks: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    try:
        tree = ast.parse(hooks.read_text(encoding="utf-8"), filename=str(hooks))
    except (OSError, SyntaxError, UnicodeError) as exc:
        return [], [f"Invalid hooks.py: {exc}"]

    assignments = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "required_apps" for target in node.targets)
    ]
    if len(assignments) != 1:
        return [], ["hooks.py must contain exactly one required_apps assignment"]
    value = assignments[0].value
    if not isinstance(value, (ast.List, ast.Tuple)):
        return [], ["required_apps must be a statically inspectable literal list or tuple"]
    required = []
    for entry in value.elts:
        if not isinstance(entry, ast.Constant) or not isinstance(entry.value, str):
            errors.append("required_apps contains a non-literal app name")
            continue
        required.append(entry.value.rsplit("/", 1)[-1])
    return required, errors


def validate(root: Path, major: int, require_patch_sections: bool = False) -> list[str]:
    errors: list[str] = []
    config = root / "pyproject.toml"
    if not config.is_file():
        return ["Missing root pyproject.toml"]
    try:
        data = tomllib.loads(config.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError) as exc:
        return [f"Invalid TOML: {exc}"]

    project = data.get("project") or {}
    if not project.get("name") or not project.get("requires-python"):
        errors.append("Missing project.name or project.requires-python")
    else:
        try:
            python_range = SpecifierSet(project["requires-python"])
            runtime = Version(f"{sys.version_info.major}.{sys.version_info.minor}.0")
            if runtime not in python_range:
                errors.append(
                    f"Current packaging runtime Python {runtime} is outside project.requires-python "
                    f"{project['requires-python']}"
                )
        except (InvalidSpecifier, TypeError) as exc:
            errors.append(f"Invalid project.requires-python: {exc}")
    if not data.get("build-system", {}).get("build-backend"):
        errors.append("Missing build-system.build-backend")

    declarations = (data.get("tool") or {}).get("bench", {}).get("frappe-dependencies")
    if not isinstance(declarations, dict):
        return errors + ["Missing or invalid [tool.bench.frappe-dependencies] TOML table"]
    expected = f">={major}.0.0,<{major + 1}.0.0"
    if declarations.get("frappe") != expected:
        errors.append(f'Expected frappe = "{expected}" for a v{major}-only target')
    for app, spec in declarations.items():
        if not isinstance(spec, str) or not spec.strip():
            errors.append(f"Empty or invalid specifier: {app}")
            continue
        try:
            SpecifierSet(spec)
        except InvalidSpecifier as exc:
            errors.append(f"Invalid specifier for {app}: {exc}")

    package = project.get("name", "").replace("-", "_")
    if package and require_patch_sections:
        errors.extend(validate_patch_manifest(root, package))
    hooks = root / package / "hooks.py"
    if not hooks.is_file():
        return errors + [f"Missing {hooks.relative_to(root)}"]
    required, hook_errors = literal_required_apps(hooks)
    errors.extend(hook_errors)
    if "frappe" in required:
        errors.append("hooks.py required_apps must not list frappe because Pilot treats it as implicit")
    undeclared = sorted(set(required) - (set(declarations) - {"frappe"}))
    if undeclared:
        errors.append("hooks.py required_apps missing from pyproject: " + ", ".join(undeclared))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo_root", type=Path)
    parser.add_argument("--major", type=int, required=True)
    parser.add_argument("--require-patch-sections", action="store_true")
    args = parser.parse_args()
    issues = validate(args.repo_root.resolve(), args.major, args.require_patch_sections)
    if issues:
        for issue in issues:
            print("FAIL:", issue)
        return 1
    print("PASS: Pilot dependency declaration and required_apps consistency")
    if args.require_patch_sections:
        print("PASS: both v16 patch sync sections declared in order")
    return 0


if __name__ == "__main__":
    sys.exit(main())
