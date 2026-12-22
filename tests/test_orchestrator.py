
import signal
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dbom import orchestrator


class TestOrchestrator(unittest.TestCase):

    def setUp(self):
        self.events = []

        self.patches = [
            patch.object(orchestrator, "load_config"),
            patch.object(orchestrator, "validate_local_guests"),
            patch.object(orchestrator, "start_guest"),
            patch.object(orchestrator, "wait_until_ready"),
            patch.object(orchestrator, "update_status"),
            patch.object(orchestrator, "reset_status"),
            patch.object(orchestrator, "logger", Mock()),
        ]

        self.mocks = [p.start() for p in self.patches]

        for patcher in self.patches:
            self.addCleanup(patcher.stop)

        (
            self.load,
            self.preflight,
            self.start_guest,
            self.health_check,
            self.update_status,
            self.reset_status,
            self.logger,
        ) = self.mocks

        self.preflight.side_effect = lambda config: (
            self.events.append("preflight")
        )

        self.start_guest.side_effect = lambda guest_type, vmid: (
            self.events.append(f"start-{guest_type}-{vmid}")
        )

        self.health_check.side_effect = lambda check, dependency_name=None: (
            self.events.append(f"check-{check['ip']}")
        )

    def set_config(self, config):
        """Return the shape expected from the validated config loader."""
        self.load.return_value = SimpleNamespace(data=config)

    def test_missing_configuration(self):
        self.load.return_value = None

        result = orchestrator.run()

        self.assertFalse(result)
        self.start_guest.assert_not_called()
        self.health_check.assert_not_called()

    def test_disabled_configuration(self):
        self.set_config({
            "enabled": False,
            "dependencies": [
                {"name": "Test", "type": "remote"}
            ],
        })

        result = orchestrator.run()

        self.assertFalse(result)
        self.preflight.assert_not_called()
        self.start_guest.assert_not_called()

    def test_empty_dependencies(self):
        self.set_config({
            "enabled": True,
            "dependencies": [],
        })

        result = orchestrator.run()

        self.assertFalse(result)
        self.preflight.assert_not_called()
        self.start_guest.assert_not_called()

    def test_preflight_failure_prevents_startup(self):
        self.set_config({
            "enabled": True,
            "dependencies": [
                {
                    "name": "Test VM",
                    "type": "local",
                    "guest_type": "qemu",
                    "vmid": 100,
                    "check": {
                        "type": "tcp",
                        "ip": "192.168.0.10",
                        "port": 445,
                    },
                }
            ],
        })

        self.preflight.side_effect = RuntimeError(
            "Simulated preflight failure"
        )

        with self.assertRaises(RuntimeError):
            orchestrator.run()

        self.start_guest.assert_not_called()
        self.health_check.assert_not_called()

    def test_dependency_order(self):
        self.set_config({
            "enabled": True,
            "primary_dependency": {
                "name": "Gateway",
                "check": {
                    "type": "tcp",
                    "ip": "192.168.0.1",
                    "port": 443,
                },
            },
            "dependencies": [
                {
                    "name": "NAS",
                    "type": "local",
                    "guest_type": "qemu",
                    "vmid": 100,
                    "check": {
                        "type": "smb",
                        "ip": "192.168.0.10",
                        "port": 445,
                    },
                },
                {
                    "name": "Remote Server",
                    "type": "remote",
                    "check": {
                        "type": "tcp",
                        "ip": "192.168.0.200",
                        "port": 8080,
                    },
                },
                {
                    "name": "DNS",
                    "type": "local",
                    "guest_type": "lxc",
                    "vmid": 120,
                    "check": {
                        "type": "dns",
                        "ip": "192.168.0.4",
                        "hostname": "offtrail.home",
                    },
                },
            ],
        })

        self.health_check.side_effect = (
            lambda check, dependency_name=None: self.events.append(
                f"check-{check['ip']}"
            )
        )

        result = orchestrator.run()

        self.assertTrue(result)

        self.assertEqual(
            self.events,
            [
                "preflight",
                "check-192.168.0.1",
                "start-qemu-100",
                "check-192.168.0.10",
                "check-192.168.0.200",
                "start-lxc-120",
                "check-192.168.0.4",
            ],
        )

        self.assertEqual(
            self.start_guest.call_args_list[0].args,
            ("qemu", 100),
        )

        self.assertEqual(
            self.start_guest.call_args_list[1].args,
            ("lxc", 120),
        )

    def test_failure_updates_error_status(self):
        self.load.side_effect = RuntimeError(
            "Simulated configuration failure"
        )

        with self.assertRaises(RuntimeError):
            orchestrator.run()

        self.update_status.assert_called()
        self.assertEqual(
            self.update_status.call_args.kwargs["state"],
            "error",
        )

    def test_sigterm_cancels_startup_cleanly(self):
        self.set_config({
            "enabled": True,
            "dependencies": [
                {
                    "name": "First VM",
                    "type": "local",
                    "guest_type": "qemu",
                    "vmid": 100,
                    "check": {
                        "type": "tcp",
                        "ip": "192.168.0.10",
                        "port": 445,
                    },
                },
                {
                    "name": "Second VM",
                    "type": "local",
                    "guest_type": "qemu",
                    "vmid": 101,
                    "check": {
                        "type": "tcp",
                        "ip": "192.168.0.11",
                        "port": 445,
                    },
                },
            ],
        })

        def send_sigterm(check, dependency_name=None):
            self.events.append(f"check-{check['ip']}")
            signal.raise_signal(signal.SIGTERM)

        self.health_check.side_effect = send_sigterm

        result = orchestrator.run()

        self.assertFalse(result)

        # Only the first guest should have been started.
        self.start_guest.assert_called_once_with("qemu", 100)

        # The second dependency must never be processed.
        self.assertNotIn("start-qemu-101", self.events)

        # Cancellation must not be reported as an error.
        self.update_status.assert_called()
        self.assertEqual(
            self.update_status.call_args.kwargs["state"],
            "cancelled",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
