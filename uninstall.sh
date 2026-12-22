
#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="/opt/dbom"
CONFIG_DIR="/etc/dbom"
ORCHESTRATION_CONFIG="/etc/dbom.json"
LOG_DIR="/var/log/dbom"
RUNTIME_DIR="/run/dbom"

STATE_DIR="/var/lib/dbom"
STATE_FILE="$STATE_DIR/installer-state"

if [[ ${EUID} -ne 0 ]]; then
    echo "Run this uninstaller as root." >&2
    exit 1
fi

PURGE=false

if [[ "${1:-}" == "--purge" ]]; then
    PURGE=true
fi

if [[ $# -gt 1 || ( $# -eq 1 && "$1" != "--purge" ) ]]; then
    echo "Usage: $0 [--purge]" >&2
    exit 2
fi

# Read and validate the installation manifest before removing anything.
MANIFEST_VALID=false

CREATED_DBOM_USER=0
CREATED_DBOM_GROUP=0
ADDED_DBOM_GROUP_MEMBERSHIP=0
ADDED_WWW_DATA_GROUP_MEMBERSHIP=0
INSTALLED_PYTHON3=0
INSTALLED_PYTHON3_VENV=0
INSTALLATION_COMPLETE=0

if [[ -f "$STATE_FILE" ]]; then
    STATE_VERSION="$(awk -F= '$1 == "STATE_VERSION" {print $2; exit}' "$STATE_FILE")"

    if [[ "$STATE_VERSION" == "1" ]]; then
        read_state_value() {
            local key="$1"
            local value

            value="$(awk -F= -v key="$key" '$1 == key {print $2; exit}' "$STATE_FILE")"

            if [[ "$value" == "1" ]]; then
                printf '1'
            else
                printf '0'
            fi
        }

        CREATED_DBOM_USER="$(read_state_value CREATED_DBOM_USER)"
        CREATED_DBOM_GROUP="$(read_state_value CREATED_DBOM_GROUP)"
        ADDED_DBOM_GROUP_MEMBERSHIP="$(read_state_value ADDED_DBOM_GROUP_MEMBERSHIP)"
        ADDED_WWW_DATA_GROUP_MEMBERSHIP="$(read_state_value ADDED_WWW_DATA_GROUP_MEMBERSHIP)"
        INSTALLED_PYTHON3="$(read_state_value INSTALLED_PYTHON3)"
        INSTALLED_PYTHON3_VENV="$(read_state_value INSTALLED_PYTHON3_VENV)"
        INSTALLATION_COMPLETE="$(read_state_value INSTALLATION_COMPLETE)"

        MANIFEST_VALID=true
    else
        echo "Warning: Unrecognized installation manifest version."
        echo "Installer-created accounts and packages will be preserved."
    fi
else
    echo "Warning: No installation manifest found."
    echo "Installer-created accounts and packages cannot be identified safely."
fi

echo "Stopping and disabling DBOM services..."

systemctl disable --now dbom-web.service dbom-config-writer.service 2>/dev/null || true

echo "Removing DBOM systemd integration..."

# Remove the Proxmox guest startup hook.
rm -f /etc/systemd/system/pve-guests.service.d/dbom.conf
rmdir /etc/systemd/system/pve-guests.service.d 2>/dev/null || true

# Remove the DBOM-specific CA bundle environment override.
rm -f /etc/systemd/system/dbom-web.service.d/ca-bundle.conf
rmdir /etc/systemd/system/dbom-web.service.d 2>/dev/null || true

# Remove DBOM service definitions.
rm -f /etc/systemd/system/dbom-web.service
rm -f /etc/systemd/system/dbom-config-writer.service

echo "Removing DBOM helper files..."

rm -f /usr/local/libexec/dbom-config-writer.py
rmdir /usr/local/libexec 2>/dev/null || true

rm -f /run/dbom-config.sock

echo "Reloading systemd..."

systemctl daemon-reload
systemctl reset-failed dbom-web.service dbom-config-writer.service 2>/dev/null || true

echo "Removing DBOM application..."

rm -rf "$APP_DIR"

if [[ "$PURGE" == true ]]; then

    echo "Removing DBOM configuration and runtime data..."

    rm -f "$ORCHESTRATION_CONFIG"
    rm -rf "$CONFIG_DIR"
    rm -rf "$LOG_DIR"
    rm -rf "$RUNTIME_DIR"

    if [[ "$MANIFEST_VALID" == true ]]; then

        echo "Removing installer-created accounts and memberships..."

        # Remove the DBOM user only if the installer created it.
        if [[ "$CREATED_DBOM_USER" == "1" ]] && id dbom >/dev/null 2>&1; then
            userdel dbom
        else
            # Restore supplementary memberships on a pre-existing user.
            if id dbom >/dev/null 2>&1; then
                if [[ "$ADDED_DBOM_GROUP_MEMBERSHIP" == "1" ]] && getent group dbom >/dev/null; then
                    gpasswd --delete dbom dbom || true
                fi

                if [[ "$ADDED_WWW_DATA_GROUP_MEMBERSHIP" == "1" ]] && getent group www-data >/dev/null; then
                    gpasswd --delete dbom www-data || true
                fi
            fi
        fi

        # Remove the DBOM group only if the installer created it.
        if [[ "$CREATED_DBOM_GROUP" == "1" ]] && getent group dbom >/dev/null; then
            if ! groupdel dbom; then
                echo "Warning: Could not remove the dbom group."
                echo "It may still contain members or be in use."
            fi
        fi

        echo "Removing installer-installed Python packages..."

        # Remove only explicitly tracked packages.
        # Do not run autoremove; shared dependencies must remain untouched.
        PACKAGES_TO_REMOVE=()

        if [[ "$INSTALLED_PYTHON3_VENV" == "1" ]]; then
            PACKAGES_TO_REMOVE+=("python3-venv")
        fi

        if [[ "$INSTALLED_PYTHON3" == "1" ]]; then
            PACKAGES_TO_REMOVE+=("python3")
        fi

        if (( ${#PACKAGES_TO_REMOVE[@]} > 0 )); then
            apt-get purge -y "${PACKAGES_TO_REMOVE[@]}" || {
                echo "Warning: Some Python packages could not be removed."
                echo "They may be required by other installed software."
            }
        fi

    else
        echo "No valid installation manifest; account and package cleanup skipped."
    fi

    # Remove the installation manifest last.
    rm -f "$STATE_FILE"
    rmdir "$STATE_DIR" 2>/dev/null || true

    echo "DBOM application, configuration, logs, runtime data, and tracked resources removed."

else
    echo "DBOM application removed. Configuration, logs, runtime data, and manifest were preserved."
    echo "The dbom user/group and tracked Python packages were preserved."
    echo "To remove everything, run: $0 --purge"
fi

echo
echo "DBOM uninstallation completed."
echo "Proxmox guest configurations and onboot settings were not changed."
echo "The Proxmox vendor pve-guests.service unit was not modified."
