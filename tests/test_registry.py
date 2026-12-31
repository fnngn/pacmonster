import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pacmonster import main as cli_main
from pacmonster import registry, update

HOST = SimpleNamespace(id="host", kind="host")
BOX = SimpleNamespace(id="101", kind="lxc")


def line(name, before, now, **more):
    return {"id": name, "before": before, "now": now, "newest": now,
            "held": False, "note": None, "failed": False, **more}


class RegistryTests(unittest.TestCase):
    """Runs real processes; only the programs behind the names are stand-ins."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.program("pct", 'shift 3; exec "$@"')
        path = patch.dict(os.environ, {"PATH": f"{self.folder}:{os.environ['PATH']}"})
        path.start()
        self.addCleanup(path.stop)

    def program(self, name, body):
        file = self.folder / name
        file.write_text(f"#!/bin/sh\n{body}\n")
        file.chmod(0o755)

    def dff(self, answer, status=0):
        (self.folder / "answer").write_text(json.dumps(answer))
        self.program(
            "dff",
            f'echo "$*" >> {self.folder}/calls\n'
            f'[ "$1" = list ] && {{ echo \'{{"version":1,"packages":[{{"id":"dff"}}]}}\'; exit 0; }}\n'
            f"cat {self.folder}/answer; exit {status}",
        )

    def calls(self):
        file = self.folder / "calls"
        return file.read_text().split("\n")[:-1] if file.exists() else []

    def run_update(self, item, command="true"):
        action = {
            "id": item.id, "name": "system", "kind": item.kind, "distro": "Debian",
            "package_manager": "apt", "command": command,
            "dff_command": registry.upgrade_command(item),
        }
        snapshot = {"id": "s", "package_count": 1, "restorable": True,
                    "packages": {"libdemo": "1"}}
        with (
            patch.object(update, "acquire_lock", return_value=True),
            patch.object(update, "release_lock"),
            patch.object(update, "build_dry_run", return_value=[action]),
            patch.object(update, "check_actions", return_value=([action], [])),
            patch.object(update, "thin_pool_warning", return_value=None),
            patch.object(update, "trim_container"),
            patch.object(update, "create_snapshot", return_value=snapshot),
            patch.object(update, "package_manifest", return_value={"libdemo": "2"}),
            patch.object(update, "emit_ghost_event"),
            patch.object(update, "emit_pool_event"),
            patch.object(update, "write_state"),
            patch.object(update, "estimate_action_seconds", return_value=None),
            redirect_stdout(StringIO()),
        ):
            return cli_main._update_report(update.perform_update(assume_yes=True))

    def test_both_managers_appear_in_one_report(self):
        self.dff({"version": 1, "packages": [
            line("dffsh", "0.6.0", "0.7.0"),
            line("other", "1.0.0", "1.0.0", held=True, note="held"),
        ]})
        for item in (HOST, BOX):
            system = self.run_update(item)["updated_systems"][0]
            self.assertEqual(
                [(p["name"], p["current_version"], p.get("manager")) for p in system["packages"]],
                [("libdemo", "2", None), ("dffsh", "0.7.0", "dff")],
            )
            self.assertEqual(system["dff"], {"success": True, "error": None, "notes": ["other: held"]})

    def test_dff_stays_off_when_the_package_manager_fails(self):
        self.dff({"version": 1, "packages": []})
        system = self.run_update(HOST, command="exit 100")["failed_systems"][0]
        self.assertEqual((system["returncode"], system["dff"]), (100, None))
        self.assertEqual(self.calls(), ["list --json"])

    def test_failures_of_dff_fail_the_system_and_name_the_reason(self):
        answers = [
            ({"version": 1, "packages": [line("dffsh", "1", "1", failed=True, note="disk full")]}, 1, "dffsh: disk full"),
            ({"version": 1, "error": "no catalog"}, 1, "no catalog"),
            ("nonsense", 0, "no readable answer"),
        ]
        for answer, status, reason in answers:
            self.dff(answer, status)
            system = self.run_update(BOX)["failed_systems"][0]
            self.assertIn(reason, system["dff"]["error"])
            self.assertEqual([p["name"] for p in system["packages"]], ["libdemo"])

    def test_without_the_registry_dff_nothing_changes(self):
        with patch.dict(os.environ, {"PATH": str(self.folder)}):
            self.assertIsNone(registry.upgrade_command(HOST))
        # dffsh up to 0.6.0 ships another dff that does not know `list`.
        self.program("dff", "echo 'Das kennt dff nicht' >&2; exit 2")
        for item in (HOST, BOX):
            self.assertIsNone(registry.upgrade_command(item))
        self.assertIsNone(self.run_update(HOST)["systems"][0]["dff"])
        # Installed, but nothing is managed with it.
        self.program("dff", "echo '{\"version\":1,\"packages\":[]}'")
        self.assertIsNone(registry.upgrade_command(HOST))

    def test_the_preview_names_both_commands(self):
        self.dff({"version": 1, "packages": []})
        self.assertEqual(registry.upgrade_command(HOST), "dff upgrade --json")
        self.assertEqual(registry.upgrade_command(BOX), "pct exec 101 -- dff upgrade --json")


if __name__ == "__main__":
    unittest.main()
