import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dbom import status


class TestReadStatus(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.status_file = Path(self.temp_dir.name) / "status.json"
        self.status_file_patch = patch.object(
            status, "STATUS_FILE", self.status_file
        )
        self.status_file_patch.start()

    def tearDown(self):
        self.status_file_patch.stop()
        self.temp_dir.cleanup()

    def test_missing_status_file(self):
        self.assertIsNone(status.read_status())

    def test_read_valid_status_file(self):
        expected = {
            "state": "waiting",
            "current_dependency": "NAS",
            "waiting_since": None,
            "message": "Waiting for NAS.",
        }

        self.status_file.write_text(
            json.dumps(expected),
            encoding="utf-8",
        )

        result = status.read_status()

        self.assertEqual(result["state"], "waiting")
        self.assertEqual(result["current_dependency"], "NAS")
        self.assertEqual(result["message"], "Waiting for NAS.")
        self.assertEqual(result["elapsed_wait_seconds"], 0)

    def test_elapsed_wait_time(self):
        waiting_since = 1000

        self.status_file.write_text(
            json.dumps({
                "state": "waiting",
                "waiting_since": waiting_since,
            }),
            encoding="utf-8",
        )

        with patch.object(status.time, "time", return_value=1065):
            result = status.read_status()

        self.assertEqual(result["elapsed_wait_seconds"], 65)


if __name__ == "__main__":
    unittest.main()
