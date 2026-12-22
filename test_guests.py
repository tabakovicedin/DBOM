
from dbom.validator import load_configuration, ConfigurationError
from dbom.guests import validate_local_guests

try:
    config = load_configuration()

    if config is None:
        print("No DBOM configuration found. Nothing to test.")
    else:
        validate_local_guests(config)
        print("Proxmox guest preflight passed.")

except ConfigurationError as exc:
    print(f"Preflight failed:\n{exc}")
    raise SystemExit(1)
