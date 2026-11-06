"""Inspect installed package versions and preserve selected versions."""

import subprocess

from .inventory import build_inventory
from .librarian import SnapshotError, package_manifest
from .lock import LOCK_FILE, release_lock


class LocksmithError(RuntimeError):
    """Raised when a lock or package database operation cannot be completed."""


def _supported_targets(target_id=None):
    inventory = build_inventory()
    targets = [
        item.__dict__
        for item in inventory
        if item.kind in ("host", "lxc")
        and item.status == "running"
        and item.package_manager in ("apt", "dnf", "pacman")
        and (target_id is None or str(item.id) == str(target_id))
    ]
    if target_id is not None and not targets:
        raise LocksmithError(f"No supported running host or container found: {target_id}")
    return targets


def inspect_packages(target_id=None):
    """Return installed package versions for supported running targets."""

    systems = []
    for target in _supported_targets(target_id):
        try:
            packages = package_manifest(target)
        except (SnapshotError, OSError) as error:
            raise LocksmithError(str(error)) from error
        systems.append({
            "id": str(target["id"]),
            "name": target["name"],
            "kind": target["kind"],
            "distro": target["distro"],
            "package_manager": target["package_manager"],
            "packages": [
                {"name": name, "version": version}
                for name, version in sorted(packages.items())
            ],
        })
    return systems


def search_packages(query, target_id=None):
    """Find installed packages by case-insensitive name or version substring."""

    query = query.strip()
    if not query:
        raise LocksmithError("Enter a package name or version fragment to search for.")
    needle = query.casefold()
    systems = inspect_packages(target_id)
    matches = []
    for system in systems:
        packages = [
            package
            for package in system["packages"]
            if needle in package["name"].casefold()
            or needle in package["version"].casefold()
        ]
        if packages:
            matches.append({**system, "packages": packages})
    return matches


def unlock_update():
    """Remove only Pacmonster's own stale update lock file."""

    try:
        existed = LOCK_FILE.exists()
        release_lock()
    except OSError as error:
        raise LocksmithError(f"Could not remove Pacmonster lock {LOCK_FILE}: {error}") from error
    return {
        "status": "unlocked" if existed else "not_locked",
        "lock_file": str(LOCK_FILE),
    }


def lock_package_version(target_id, package_name, version):
    """Hold a package at its currently installed version using native tools."""

    targets = _supported_targets(target_id)
    target = targets[0]
    try:
        packages = package_manifest(target)
    except (SnapshotError, OSError) as error:
        raise LocksmithError(str(error)) from error

    installed_version = packages.get(package_name)
    if installed_version is None:
        raise LocksmithError(
            f"Package {package_name!r} is not installed on {target['name']}."
        )
    if version != installed_version:
        raise LocksmithError(
            f"Only the installed version can be locked: {package_name} is "
            f"{installed_version}, not {version}."
        )

    package_manager = target["package_manager"]
    if package_manager == "apt":
        operation = ["apt-mark", "hold", package_name]
    elif package_manager == "dnf":
        rpm_command = [
            "rpm",
            "-q",
            "--qf",
            "%{EPOCHNUM}:%{VERSION}-%{RELEASE}.%{ARCH}\n",
            package_name,
        ]
        if target["kind"] == "lxc":
            rpm_command = ["pct", "exec", str(target["id"]), "--", *rpm_command]
        try:
            rpm_result = subprocess.run(
                rpm_command,
                text=True,
                capture_output=True,
                check=False,
            )
        except OSError as error:
            raise LocksmithError(f"Could not inspect {package_name} with rpm: {error}") from error
        if rpm_result.returncode != 0:
            detail = rpm_result.stderr.strip() or rpm_result.stdout.strip() or str(
                rpm_result.returncode
            )
            raise LocksmithError(f"Could not inspect {package_name} with rpm: {detail}")
        epoch_version = rpm_result.stdout.strip()
        epoch, separator, reported_version = epoch_version.partition(":")
        if not separator or not epoch.isdigit() or reported_version != installed_version:
            raise LocksmithError(
                f"Could not verify the exact installed version of {package_name} on "
                f"{target['name']}."
            )
        operation = ["dnf", "versionlock", "add", f"{package_name}-{epoch_version}"]
    else:
        raise LocksmithError(
            f"Exact version locking is not supported for {package_manager} on "
            f"{target['name']}; pacman has no native version-lock command."
        )

    command = (
        ["pct", "exec", str(target["id"]), "--", *operation]
        if target["kind"] == "lxc"
        else operation
    )
    try:
        result = subprocess.run(command, text=True, capture_output=True, check=False)
    except OSError as error:
        raise LocksmithError(f"Could not run {' '.join(operation)}: {error}") from error
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip() or str(result.returncode)
        raise LocksmithError(f"Could not lock {package_name} on {target['name']}: {detail}")

    return {
        "status": "locked",
        "target": target["name"],
        "target_id": str(target["id"]),
        "package": package_name,
        "version": installed_version,
        "package_manager": package_manager,
    }
