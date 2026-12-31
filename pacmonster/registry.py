"""Packages from the dffrnc registry, managed by the `dff` command."""

import json
import subprocess

PROBE_TIMEOUT_SECONDS = 15


def _answer(text):
    """Return the versioned JSON answer of dff, or None for anything else."""

    try:
        answer = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(answer, dict) or answer.get("version") != 1:
        return None
    return answer


def upgrade_command(item):
    """Return the dff upgrade command, or None if dff manages nothing there.

    Older dffsh releases ship an unrelated `dff`, so the answer is checked
    instead of only looking for the program.
    """

    prefix = ["pct", "exec", str(item.id), "--"] if item.kind == "lxc" else []
    try:
        result = subprocess.run(
            [*prefix, "dff", "list", "--json"],
            text=True,
            capture_output=True,
            check=False,
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    answer = _answer(result.stdout)
    if answer is None or not answer.get("packages"):
        return None
    return " ".join([*prefix, "dff", "upgrade", "--json"])


def read_upgrade(text, returncode):
    """Translate the answer of `dff upgrade --json` into report fields."""

    answer = _answer(text)
    lines = answer.get("packages") if answer else None
    if not isinstance(lines, list):
        error = answer.get("error") if answer else None
        return {
            "success": False,
            "error": str(error or f"dff gave no readable answer (status {returncode})"),
            "notes": [],
            "packages": [],
        }

    packages = []
    notes = []
    failures = []
    for line in lines:
        before, now = line.get("before"), line.get("now")
        if before != now:
            change = "updated"
            if before is None:
                change = "installed"
            elif now is None:
                change = "removed"
            packages.append({
                "name": line["id"],
                "change": change,
                "previous_version": before,
                "current_version": now,
                "manager": "dff",
            })
        if line.get("note"):
            text = f"{line['id']}: {line['note']}"
            (failures if line.get("failed") else notes).append(text)
        elif line.get("failed"):
            failures.append(f"{line['id']}: failed")
    success = returncode == 0 and not failures
    return {
        "success": success,
        "error": None if success else "; ".join(failures) or f"dff status {returncode}",
        "notes": notes,
        "packages": packages,
    }
