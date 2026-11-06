import subprocess
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pacmonster.locksmith import (
    LocksmithError,
    inspect_packages,
    lock_package_version,
    search_packages,
    unlock_update,
)


def target(target_id="host", manager="apt", kind="host"):
    return SimpleNamespace(
        id=target_id,
        name="test-system",
        kind=kind,
        distro="debian",
        status="running",
        package_manager=manager,
    )


class LocksmithTests(unittest.TestCase):
    @patch("pacmonster.locksmith.package_manifest", return_value={"zlib": "1.2", "bash": "5.2"})
    @patch("pacmonster.locksmith.build_inventory")
    def test_inspect_returns_installed_versions_in_name_order(self, build_inventory, package_manifest):
        build_inventory.return_value = [target()]

        result = inspect_packages()

        self.assertEqual(result[0]["id"], "host")
        self.assertEqual(
            result[0]["packages"],
            [{"name": "bash", "version": "5.2"}, {"name": "zlib", "version": "1.2"}],
        )
        package_manifest.assert_called_once()

    @patch("pacmonster.locksmith.package_manifest")
    @patch("pacmonster.locksmith.build_inventory")
    def test_search_matches_package_name_or_version_case_insensitively(
        self, build_inventory, package_manifest
    ):
        build_inventory.return_value = [target("host"), target("101", kind="lxc")]
        package_manifest.side_effect = [
            {"bash": "5.2", "libc": "2.38"},
            {"Bash-completion": "2.11", "kernel": "6.8"},
        ]

        result = search_packages("BASH")

        self.assertEqual([system["id"] for system in result], ["host", "101"])
        self.assertEqual(
            [package["name"] for system in result for package in system["packages"]],
            ["bash", "Bash-completion"],
        )

    @patch("pacmonster.locksmith.inspect_packages", return_value=[])
    def test_search_rejects_empty_query(self, inspect):
        with self.assertRaisesRegex(LocksmithError, "Enter a package name"):
            search_packages("  ")
        inspect.assert_not_called()

    @patch("pacmonster.locksmith.subprocess.run")
    @patch("pacmonster.locksmith.package_manifest", return_value={"bash": "5.2"})
    @patch("pacmonster.locksmith.build_inventory")
    def test_lock_holds_only_the_exact_installed_apt_version(
        self, build_inventory, package_manifest, run
    ):
        build_inventory.return_value = [target()]
        run.return_value = subprocess.CompletedProcess([], 0, "", "")

        result = lock_package_version("host", "bash", "5.2")

        self.assertEqual(result["status"], "locked")
        run.assert_called_once_with(
            ["apt-mark", "hold", "bash"],
            text=True,
            capture_output=True,
            check=False,
        )

    @patch("pacmonster.locksmith.subprocess.run")
    @patch(
        "pacmonster.locksmith.package_manifest",
        return_value={"bash": "5.2-1.fc40.x86_64"},
    )
    @patch("pacmonster.locksmith.build_inventory")
    def test_dnf_lock_preserves_the_package_epoch(
        self, build_inventory, package_manifest, run
    ):
        build_inventory.return_value = [target(manager="dnf")]
        run.side_effect = [
            subprocess.CompletedProcess([], 0, "2:5.2-1.fc40.x86_64\n", ""),
            subprocess.CompletedProcess([], 0, "", ""),
        ]

        result = lock_package_version("host", "bash", "5.2-1.fc40.x86_64")

        self.assertEqual(result["status"], "locked")
        self.assertEqual(run.call_args_list[0].args[0][0], "rpm")
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["dnf", "versionlock", "add", "bash-2:5.2-1.fc40.x86_64"],
        )

    @patch("pacmonster.locksmith.subprocess.run")
    @patch("pacmonster.locksmith.package_manifest", return_value={"bash": "5.2"})
    @patch("pacmonster.locksmith.build_inventory")
    def test_lock_rejects_versions_not_currently_installed(
        self, build_inventory, package_manifest, run
    ):
        build_inventory.return_value = [target()]

        with self.assertRaisesRegex(LocksmithError, "Only the installed version"):
            lock_package_version("host", "bash", "5.3")

        run.assert_not_called()

    @patch("pacmonster.locksmith.package_manifest", return_value={"bash": "5.2"})
    @patch("pacmonster.locksmith.build_inventory")
    def test_pacman_exact_version_lock_is_reported_as_unsupported(
        self, build_inventory, package_manifest
    ):
        build_inventory.return_value = [target(manager="pacman")]

        with self.assertRaisesRegex(LocksmithError, "pacman has no native"):
            lock_package_version("host", "bash", "5.2")

    @patch("pacmonster.locksmith.release_lock")
    @patch("pacmonster.locksmith.LOCK_FILE")
    def test_unlock_reports_when_lock_was_removed(self, lock_file, release_lock):
        lock_file.exists.return_value = True
        lock_file.__str__ = lambda self: "/tmp/update.lock"

        result = unlock_update()

        self.assertEqual(result["status"], "unlocked")
        release_lock.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
