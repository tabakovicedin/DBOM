
import unittest
from unittest.mock import MagicMock, patch

from dbom.cancellation import reset_cancellation
from dbom.healthchecks.dns import check_dns


class TestDNSHealthCheck(unittest.TestCase):

    def setUp(self):
        reset_cancellation()

    @patch("dbom.healthchecks.dns.query_dns", return_value=["192.168.0.4"])
    def test_successful_resolution(self, query_dns):
        on_unavailable = MagicMock()

        result = check_dns(
            "192.168.0.4",
            "offtrail.home",
            expected_value="192.168.0.4",
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        query_dns.assert_called_once()
        on_unavailable.assert_not_called()

    @patch("dbom.healthchecks.dns.wait_or_cancel", return_value=False)
    @patch("dbom.healthchecks.dns.query_dns")
    def test_unavailable_then_success(self, query_dns, wait):
        query_dns.side_effect = [
            [],
            ["192.168.0.4"],
        ]

        on_unavailable = MagicMock()

        result = check_dns(
            "192.168.0.4",
            "offtrail.home",
            expected_value="192.168.0.4",
            on_unavailable=on_unavailable,
        )

        self.assertTrue(result)
        self.assertEqual(query_dns.call_count, 2)
        on_unavailable.assert_called_once()
        wait.assert_called_once_with(2)

    @patch("dbom.healthchecks.dns.query_dns")
    @patch("dbom.healthchecks.dns.raise_if_cancelled")
    def test_cancellation_does_not_report_unavailability(
        self,
        raise_if_cancelled,
        query_dns,
    ):
        from dbom.cancellation import StartupCancelled

        raise_if_cancelled.side_effect = StartupCancelled()

        on_unavailable = MagicMock()

        with self.assertRaises(StartupCancelled):
            check_dns(
                "192.168.0.4",
                "offtrail.home",
                on_unavailable=on_unavailable,
            )

        query_dns.assert_not_called()
        on_unavailable.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
