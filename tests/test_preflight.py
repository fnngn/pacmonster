import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pacmonster import preflight

LVS_OUTPUT = "  data,twi-aotz--,91.50,4.00\n  root,-wi-ao----,,\n"


def completed(stdout="", returncode=0):
    return SimpleNamespace(stdout=stdout, returncode=returncode)


class PreflightTests(unittest.TestCase):
    def test_thin_pool_parses_only_pools(self):
        with patch.object(preflight, "_run", return_value=completed(LVS_OUTPUT)):
            self.assertEqual(preflight.thin_pool_usage(), [("data", 91.5, 4.0)])
            self.assertIn("92%", preflight.thin_pool_problem())

    def test_read_only_container_is_skipped_and_healthy_one_kept(self):
        def fake_run(command, timeout=preflight.PROBE_TIMEOUT_SECONDS):
            if command[0] == "lvs":
                return completed("  data,twi-aotz--,40.00,3.00\n")
            if command[-1] == "/proc/mounts":
                options = "rw,emergency_ro" if command[2] == "101" else "rw,relatime"
                return completed(f"/dev/x / ext4 {options} 0 0\n")
            return completed("Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/x 100 1 9999999 1% /\n")

        actions = [
            {"id": "101", "name": "a", "kind": "lxc"},
            {"id": "102", "name": "b", "kind": "lxc"},
            {"id": "host", "name": "h", "kind": "host"},
        ]
        with patch.object(preflight, "_run", side_effect=fake_run):
            safe, skipped = preflight.check_actions(actions)
        self.assertEqual([a["id"] for a in safe], ["102", "host"])
        self.assertEqual([a["id"] for a, _ in skipped], ["101"])
        self.assertIn("read-only", skipped[0][1])

    def test_full_pool_skips_every_container_but_not_host(self):
        actions = [{"id": "101", "name": "a", "kind": "lxc"},
                   {"id": "host", "name": "h", "kind": "host"}]
        with patch.object(preflight, "_run", return_value=completed(LVS_OUTPUT)):
            safe, skipped = preflight.check_actions(actions)
        self.assertEqual([a["id"] for a in safe], ["host"])
        self.assertIn("thin pool", skipped[0][1])


if __name__ == "__main__":
    unittest.main()
