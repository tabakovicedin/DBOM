
import json
import os
import tempfile
import unittest

from dbom.config import load_config


class TestConfiguration(unittest.TestCase):

    def test_invalid_configuration(self):
        from dbom.validator import ConfigurationError

        path = self.create_config({
            "schema_version": 1,
            "enabled": True,
            "dependencies": "not-a-list",
        })

        with self.assertRaises(ConfigurationError):
            load_config(path)

    def create_config(self, data):
        temporary = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".json",
            delete=False,
        )

        json.dump(data, temporary)
        temporary.close()

        self.addCleanup(os.unlink, temporary.name)
        return temporary.name

    def test_missing_configuration(self):
        path = "/tmp/dbom-config-file-that-does-not-exist.json"

        self.assertIsNone(load_config(path))

    def test_disabled_configuration(self):
        path = self.create_config({
            "schema_version": 1,
            "enabled": False,
            "dependencies": [],
        })

        config = load_config(path)

        self.assertIsNotNone(config)
        self.assertFalse(config.enabled)
        self.assertFalse(config.active)
        self.assertIsNone(config.primary_dependency)
        self.assertEqual(config.dependencies, [])

    def test_enabled_configuration(self):
        dependency = {
            "name": "Gateway",
            "type": "remote",
            "check": {
                "type": "tcp",
                "ip": "192.168.0.1",
                "port": 53,
            },
        }

        path = self.create_config({
            "schema_version": 1,
            "enabled": True,
            "dependencies": [dependency],
        })

        config = load_config(path)

        self.assertTrue(config.enabled)
        self.assertTrue(config.active)
        self.assertEqual(config.dependencies, [dependency])


if __name__ == "__main__":
    unittest.main(verbosity=2)
