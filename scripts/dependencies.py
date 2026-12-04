"""Install or verify an isolated ChargePilot dependency profile."""

import argparse
import re
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "requirements.txt"

PROFILE_GROUPS = {
    "backend": ("core", "runtime", "test", "dev"),
    "runtime": ("core", "runtime"),
    "simulator": ("core", "test"),
}

BOOTSTRAP = {"pip", "setuptools", "wheel"}
UPSTREAM_UNUSED = {"gurobipy", "matplotlib", "networkx", "pandas"}


def canonical(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def package_name(spec: str) -> str:
    return canonical(spec.split("[", 1)[0])


def read_manifest():
    groups = {}
    pins = {}

    for raw in MANIFEST.read_text(encoding="utf-8").splitlines():
        if raw.startswith("# profile "):
            name, roots = raw.removeprefix("# profile ").split(":", 1)

            if name in groups:
                raise ValueError(f"Duplicate group: {name}")

            groups[name] = roots.split()

        elif line := raw.split("#", 1)[0].strip():
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s;]+)", line)

            if match is None:
                raise ValueError(f"Invalid constraint: {line}")

            name, version = canonical(match[1]), match[2]

            if name in pins:
                raise ValueError(f"Duplicate constraint: {name}")

            pins[name] = version

    expected = {"core", "runtime", "test", "dev", "no-deps"}

    if groups.keys() != expected or any(not roots for roots in groups.values()):
        raise ValueError(f"Invalid dependency groups; expected {sorted(expected)}")

    for roots in groups.values():
        for spec in roots:
            if not re.fullmatch(r"[\w.-]+(?:\[[\w,-]+\])?", spec) or package_name(spec) not in pins:
                raise ValueError(f"Root absent from constraints or invalid: {spec}")

    if groups["no-deps"] != ["ev2gym"] or any(
        package_name(spec) == "ev2gym" for group, roots in groups.items() if group != "no-deps" for spec in roots
    ):
        raise ValueError("Only EV2Gym may be installed with --no-deps.")

    return groups, pins


def check_venv():
    config = Path(sys.prefix) / "pyvenv.cfg"

    if sys.version_info[:2] != (3, 12):
        raise ValueError(f"Python 3.12 required, found {sys.version}")

    if sys.prefix == sys.base_prefix or not config.is_file():
        raise ValueError("Activate an isolated virtual environment first.")

    if not re.search(
        r"^include-system-site-packages\s*=\s*false\s*$",
        config.read_text(),
        re.MULTILINE | re.IGNORECASE,
    ):
        raise ValueError("The venv must not inherit system site-packages.")


def forbidden_packages(profile, groups):
    forbidden = UPSTREAM_UNUSED.copy()
    if profile == "simulator":
        forbidden.update(package_name(spec) for spec in groups["runtime"] + groups["dev"])
    elif profile == "runtime":
        forbidden.update({"ruff", "pytest", "pytest-asyncio", "socksio"})
    return forbidden


def check_install_environment(profile, groups, pins):
    installed = {canonical(dist.metadata["Name"]) for dist in distributions()}
    extras = installed - pins.keys() - BOOTSTRAP
    forbidden = installed & forbidden_packages(profile, groups)
    if extras or forbidden:
        details = [f"outside manifest: {name}" for name in sorted(extras - forbidden)]
        details.extend(f"forbidden in {profile}: {name}" for name in sorted(forbidden))
        raise ValueError(
            f"Cannot install {profile} in this venv ({', '.join(details)}). "
            f"Create a new isolated Python 3.12 venv at an unused path and run 'install {profile}' there."
        )


def verify(profile, roots, groups, pins):
    errors = []
    installed = {}

    for dist in distributions():
        name = canonical(dist.metadata["Name"])

        if name in installed:
            errors.append(f"Duplicate distribution: {name}")

        installed[name] = dist.version

        if name not in BOOTSTRAP and pins.get(name) != dist.version:
            errors.append(f"{name}=={dist.version}: expected {pins.get(name, 'an explicit pin')}")

    required = {package_name(spec) for spec in roots + groups["no-deps"]}

    if profile == "backend":
        required.add("socksio")

    errors.extend(f"Missing: {name}" for name in sorted(required - installed.keys()))

    errors.extend(
        f"Unexpected in {profile}: {name}" for name in sorted(forbidden_packages(profile, groups) & installed.keys())
    )

    result = subprocess.run(
        [sys.executable, "-m", "pip", "check"],
        capture_output=True,
        text=True,
        check=False,
    )

    allowed = UPSTREAM_UNUSED | ({"pyyaml"} if profile == "simulator" else set())

    ignored = []

    for line in (result.stdout + result.stderr).splitlines():
        match = re.fullmatch(
            r"ev2gym ([^ ]+) requires ([^,]+), which is not installed\.",
            line,
            re.IGNORECASE,
        )

        if match and match[1] == pins["ev2gym"] and canonical(match[2]) in allowed:
            ignored.append(line)

        elif line.strip() and line.strip() != "No broken requirements found.":
            errors.append(line)

    if result.returncode not in (0, 1) or (result.returncode == 1 and not ignored and not errors):
        errors.append(f"pip check exited {result.returncode}")

    print(f"Python {sys.version.split()[0]}; profile: {profile}")

    for name, version in sorted(installed.items()):
        print(f"  {name}=={version}")

    for line in ignored:
        print(f"  Documented upstream exception: {line}")

    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)

    return int(bool(errors))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "action",
        choices=("install", "check"),
    )

    parser.add_argument(
        "profile",
        choices=PROFILE_GROUPS,
    )

    args = parser.parse_args()

    try:
        check_venv()
        groups, pins = read_manifest()

        roots = [spec for group in PROFILE_GROUPS[args.profile] for spec in groups[group]]

        if args.action == "install":
            check_install_environment(args.profile, groups, pins)
            pip = [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-c",
                str(MANIFEST),
            ]

            subprocess.run(pip + roots, check=True)

            subprocess.run(
                pip + ["--no-deps"] + groups["no-deps"],
                check=True,
            )

        return verify(
            args.profile,
            roots,
            groups,
            pins,
        )

    except (ValueError, subprocess.CalledProcessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
