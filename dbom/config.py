
"""DBOM configuration access."""

from dataclasses import dataclass
from typing import Optional

from .validator import (
    load_configuration,
    validate_configuration,
)


DEFAULT_CONFIG_FILE = "/etc/dbom.json"


@dataclass(frozen=True)
class Configuration:
    """Validated DBOM configuration."""

    data: dict

    @property
    def enabled(self) -> bool:
        return self.data["enabled"]

    @property
    def primary_dependency(self) -> Optional[dict]:
        return self.data.get("primary_dependency")

    @property
    def dependencies(self) -> list:
        return self.data["dependencies"]

    @property
    def active(self) -> bool:
        return self.data["enabled"] and bool(self.data["dependencies"])


def load_config(filename=DEFAULT_CONFIG_FILE):
    """
    Load and validate DBOM configuration.

    Returns None when the configuration file does not exist.
    Raises ConfigurationError when the configuration is invalid.
    """

    data = load_configuration(filename)

    if data is None:
        return None

    validate_configuration(data)

    return Configuration(data=data)
