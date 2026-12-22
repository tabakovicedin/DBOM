
#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="/opt/dbom"
CONFIG_DIR="/etc/dbom"
CONFIG_FILE="$CONFIG_DIR/dbom.conf"
ORCHESTRATION_CONFIG="/etc/dbom.json"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# Installation manifest.
STATE_DIR="/var/lib/dbom"
STATE_FILE="$STATE_DIR/installer-state"

# Private CA bundle used by DBOM's Proxmox API connections.
DBOM_CERT_DIR="$APP_DIR/certs"
DBOM_CA_BUNDLE="$DBOM_CERT_DIR/ca-bundle.pem"
SYSTEM_CA_BUNDLE="/etc/ssl/certs/ca-certificates.crt"
PROXMOX_CA="/etc/pve/pve-root-ca.pem"

if [[ ${EUID} -ne 0 ]]; then
    echo "Run this installer as root." >&2
    exit 1
fi

if [[ ! -x /usr/bin/pveversion ]]; then
    echo "Proxmox VE was not detected (pveversion is missing)." >&2
    exit 1
fi

if [[ ! -d "$SCRIPT_DIR/dbom" || ! -f "$SCRIPT_DIR/bin/dbom" || ! -f "$SCRIPT_DIR/requirements.txt" ]]; then
    echo "Run install.sh from the extracted DBOM package directory." >&2
    exit 1
fi

PVE_VERSION="$(pveversion 2>/dev/null | head -n1 || true)"
echo "Installing DBOM on ${PVE_VERSION:-Proxmox VE}."

# Create or load the installation manifest.
install -d -o root -g root -m 0700 "$STATE_DIR"

read_state_value() {
    local key="$1"
    local value

    value="$(awk -F= -v key="$key" '$1 == key {print $2; exit}' "$STATE_FILE" 2>/dev/null || true)"

    if [[ "$value" == "1" ]]; then
        printf '1'
    else
        printf '0'
    fi
}

if [[ -f "$STATE_FILE" ]]; then
    CREATED_DBOM_USER="$(read_state_value CREATED_DBOM_USER)"
    CREATED_DBOM_GROUP="$(read_state_value CREATED_DBOM_GROUP)"
    ADDED_DBOM_GROUP_MEMBERSHIP="$(read_state_value ADDED_DBOM_GROUP_MEMBERSHIP)"
    ADDED_WWW_DATA_GROUP_MEMBERSHIP="$(read_state_value ADDED_WWW_DATA_GROUP_MEMBERSHIP)"
    INSTALLED_PYTHON3="$(read_state_value INSTALLED_PYTHON3)"
    INSTALLED_PYTHON3_VENV="$(read_state_value INSTALLED_PYTHON3_VENV)"
    INSTALLATION_COMPLETE="$(read_state_value INSTALLATION_COMPLETE)"
else
    CREATED_DBOM_USER=0
    CREATED_DBOM_GROUP=0
    ADDED_DBOM_GROUP_MEMBERSHIP=0
    ADDED_WWW_DATA_GROUP_MEMBERSHIP=0
    INSTALLED_PYTHON3=0
    INSTALLED_PYTHON3_VENV=0
    INSTALLATION_COMPLETE=0
fi

write_state() {
    local temporary_file="${STATE_FILE}.tmp"

    cat > "$temporary_file" <<EOF
STATE_VERSION=1
CREATED_DBOM_USER=${CREATED_DBOM_USER}
CREATED_DBOM_GROUP=${CREATED_DBOM_GROUP}
ADDED_DBOM_GROUP_MEMBERSHIP=${ADDED_DBOM_GROUP_MEMBERSHIP}
ADDED_WWW_DATA_GROUP_MEMBERSHIP=${ADDED_WWW_DATA_GROUP_MEMBERSHIP}
INSTALLED_PYTHON3=${INSTALLED_PYTHON3}
INSTALLED_PYTHON3_VENV=${INSTALLED_PYTHON3_VENV}
INSTALLATION_COMPLETE=${INSTALLATION_COMPLETE}
EOF

    chown root:root "$temporary_file"
    chmod 0600 "$temporary_file"
    mv -f "$temporary_file" "$STATE_FILE"
}

# Mark the installation as incomplete until all steps succeed.
INSTALLATION_COMPLETE=0
write_state

# Create the DBOM group if necessary.
if ! getent group dbom >/dev/null; then
    CREATED_DBOM_GROUP=1
    write_state
    groupadd --system dbom
fi

# Create the DBOM user or repair its supplementary memberships.
if ! id dbom >/dev/null 2>&1; then
    CREATED_DBOM_USER=1
    write_state

    useradd --system \
        --gid dbom \
        --groups www-data \
        --home-dir /nonexistent \
        --shell /usr/sbin/nologin \
        dbom
else
    EXISTING_GROUPS=" $(id -nG dbom) "

    if [[ "$EXISTING_GROUPS" != *" dbom "* ]]; then
        ADDED_DBOM_GROUP_MEMBERSHIP=1
    fi

    if [[ "$EXISTING_GROUPS" != *" www-data "* ]]; then
        ADDED_WWW_DATA_GROUP_MEMBERSHIP=1
    fi

    write_state

    usermod --append --groups dbom,www-data dbom
fi

# Ensure Python and the Debian virtual environment package are installed.
package_installed() {
    dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q 'install ok installed'
}

if ! command -v python3 >/dev/null || ! package_installed python3-venv; then
    if ! package_installed python3; then
        INSTALLED_PYTHON3=1
    fi

    if ! package_installed python3-venv; then
        INSTALLED_PYTHON3_VENV=1
    fi

    # Record package ownership before installing anything.
    write_state

    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y python3 python3-venv
fi

# First-install configuration.
if [[ ! -f "$CONFIG_FILE" ]]; then

    read -r -p "Web listening address [0.0.0.0]: " WEB_HOST
    WEB_HOST="${WEB_HOST:-0.0.0.0}"

    read -r -p "Web interface port [9006]: " WEB_PORT
    WEB_PORT="${WEB_PORT:-9006}"

    if ! [[ "$WEB_PORT" =~ ^[0-9]+$ ]] || (( WEB_PORT < 1 || WEB_PORT > 65535 )); then
        echo "Invalid TCP port: $WEB_PORT" >&2
        exit 1
    fi

    NODE_NAME="$(hostname -f 2>/dev/null || hostname)"
    DEFAULT_API_URL="https://${NODE_NAME}:8006/api2/json"

    read -r -p "Proxmox API endpoint [$DEFAULT_API_URL]: " API_URL
    API_URL="${API_URL:-$DEFAULT_API_URL}"

    if [[ ! "$API_URL" =~ ^https?://[^/]+(/.*)?$ ]]; then
        echo "Invalid Proxmox API URL." >&2
        exit 1
    fi

    # HTTPS configuration.
    WEB_HTTPS=true

    DEFAULT_CERT="/etc/pve/local/pve-ssl.pem"
    DEFAULT_KEY="/etc/pve/local/pve-ssl.key"

    echo
    echo "HTTPS certificate configuration:"
    echo "  [1] Use Proxmox default certificate"
    echo "  [2] Use custom certificate and private key"

    read -r -p "Certificate selection [1]: " CERT_CHOICE
    CERT_CHOICE="${CERT_CHOICE:-1}"

    case "$CERT_CHOICE" in
        1)
            CERT_PATH="$DEFAULT_CERT"
            KEY_PATH="$DEFAULT_KEY"
            ;;
        2)
            read -r -p "Path to HTTPS certificate: " CERT_PATH
            read -r -p "Path to HTTPS private key: " KEY_PATH
            ;;
        *)
            echo "Invalid selection. Choose 1 or 2." >&2
            exit 1
            ;;
    esac

    # Validate certificate and private key.
    if [[ -z "$CERT_PATH" || -z "$KEY_PATH" ]]; then
        echo "Both certificate and private-key paths are required." >&2
        exit 1
    fi

    if [[ ! -r "$CERT_PATH" ]]; then
        echo "Certificate is not readable: $CERT_PATH" >&2
        exit 1
    fi

    if [[ ! -r "$KEY_PATH" ]]; then
        echo "Private key is not readable: $KEY_PATH" >&2
        exit 1
    fi

    if ! openssl x509 -in "$CERT_PATH" -noout >/dev/null 2>&1; then
        echo "Invalid HTTPS certificate: $CERT_PATH" >&2
        exit 1
    fi

    if ! openssl pkey -in "$KEY_PATH" -noout >/dev/null 2>&1; then
        echo "Invalid HTTPS private key: $KEY_PATH" >&2
        exit 1
    fi

    if ! runuser -u dbom -- test -r "$CERT_PATH" || \
       ! runuser -u dbom -- test -r "$KEY_PATH"; then
        echo "The dbom service account cannot read the selected certificate or private key." >&2
        echo "Grant read access to the dbom service account or its www-data group." >&2
        exit 1
    fi

else
    echo "Existing $CONFIG_FILE found; preserving it and skipping first-install prompts."
fi

# Create application directories.
install -d -o root -g dbom -m 0750 "$APP_DIR" "$CONFIG_DIR" /var/log/dbom

# Replace application files only; configuration and runtime data are kept separately.
find "$APP_DIR" -mindepth 1 -maxdepth 1 ! -name venv -exec rm -rf -- {} +

cp -a "$SCRIPT_DIR/bin" "$SCRIPT_DIR/dbom" "$SCRIPT_DIR/tests" "$APP_DIR/"
cp "$SCRIPT_DIR/requirements.txt" "$APP_DIR/requirements.txt"
cp "$SCRIPT_DIR/LICENSE" "$APP_DIR/LICENSE"

chown -R root:dbom "$APP_DIR"

find "$APP_DIR" -path "$APP_DIR/venv" -prune -o -type d -exec chmod 0750 {} +
find "$APP_DIR" -path "$APP_DIR/venv" -prune -o -type f -exec chmod 0640 {} +

chmod 0750 "$APP_DIR/bin/dbom"
chmod 0755 "$APP_DIR/bin/dbom-web"

# Create or repair the Python virtual environment.
if [[ ! -x "$APP_DIR/venv/bin/python" ]] || \
   ! "$APP_DIR/venv/bin/python" -m pip --version >/dev/null 2>&1; then

    echo "Creating Python virtual environment..."
    rm -rf "$APP_DIR/venv"
    python3 -m venv "$APP_DIR/venv"
fi

echo "Installing Python dependencies..."

"$APP_DIR/venv/bin/python" -m pip install --disable-pip-version-check --upgrade pip

"$APP_DIR/venv/bin/python" -m pip install \
    --disable-pip-version-check \
    --requirement "$APP_DIR/requirements.txt"

chown -R root:dbom "$APP_DIR/venv"
chmod -R g+rX "$APP_DIR/venv"

# Build DBOM's private CA bundle.
# Keep the normal system CA certificates and append the local Proxmox CA.
echo "Configuring DBOM's CA trust..."

install -d -o root -g dbom -m 0750 "$DBOM_CERT_DIR"

cat "$SYSTEM_CA_BUNDLE" "$PROXMOX_CA" > "$DBOM_CA_BUNDLE"

chown root:dbom "$DBOM_CA_BUNDLE"
chmod 0640 "$DBOM_CA_BUNDLE"

# Create DBOM configuration if it doesn't already exist.
if [[ ! -f "$CONFIG_FILE" ]]; then
    cat > "$CONFIG_FILE" <<EOF
[DBOM]
host = ${WEB_HOST}
port = ${WEB_PORT}
hostname = ${NODE_NAME}
https = ${WEB_HTTPS}
certificate = ${CERT_PATH}
private_key = ${KEY_PATH}
proxmox_api = ${API_URL}
session_lifetime = 28800
EOF

    chown root:dbom "$CONFIG_FILE"
    chmod 0640 "$CONFIG_FILE"
fi

# Create orchestration configuration if missing.
if [[ ! -e "$ORCHESTRATION_CONFIG" ]]; then
    cat > "$ORCHESTRATION_CONFIG" <<'EOF'
{
    "schema_version": 1,
    "enabled": false,
    "dependencies": []
}
EOF
    chown root:dbom "$ORCHESTRATION_CONFIG"
    chmod 0640 "$ORCHESTRATION_CONFIG"
fi

# Install systemd services and configuration writer.
install -d -o root -g root -m 0755 /usr/local/libexec

install -o root -g root -m 0755 \
    "$SCRIPT_DIR/packaging/dbom-config-writer.py" \
    /usr/local/libexec/dbom-config-writer.py

install -o root -g root -m 0644 \
    "$SCRIPT_DIR/packaging/dbom-web.service" \
    /etc/systemd/system/dbom-web.service

install -o root -g root -m 0644 \
    "$SCRIPT_DIR/packaging/dbom-config-writer.service" \
    /etc/systemd/system/dbom-config-writer.service

# Configure the DBOM web service to use its private CA bundle.
install -d -o root -g root -m 0755 \
    /etc/systemd/system/dbom-web.service.d

cat > /etc/systemd/system/dbom-web.service.d/ca-bundle.conf <<EOF
[Service]
Environment="SSL_CERT_FILE=${DBOM_CA_BUNDLE}"
EOF

chmod 0644 /etc/systemd/system/dbom-web.service.d/ca-bundle.conf

# Integrate DBOM with Proxmox guest startup.
install -d -o root -g root -m 0755 \
    /etc/systemd/system/pve-guests.service.d

cat > /etc/systemd/system/pve-guests.service.d/dbom.conf <<'EOF'
[Service]
ExecStartPre=-/opt/dbom/bin/dbom start
EOF

chmod 0644 /etc/systemd/system/pve-guests.service.d/dbom.conf

# Set log directory permissions.
chown root:dbom /var/log/dbom
chmod 0750 /var/log/dbom

# Enable and start services.
systemctl daemon-reload
systemctl enable dbom-web.service dbom-config-writer.service

systemctl restart dbom-config-writer.service
systemctl restart dbom-web.service

# Verify services.
if ! systemctl is-active --quiet dbom-config-writer.service; then
    echo "DBOM config-writer service did not start." >&2
    systemctl --no-pager --full status dbom-config-writer.service || true
    exit 1
fi

if ! systemctl is-active --quiet dbom-web.service; then
    echo "DBOM web service did not start." >&2
    systemctl --no-pager --full status dbom-web.service || true
    exit 1
fi

systemctl daemon-reload

# Mark the installation as completed.
INSTALLATION_COMPLETE=1
write_state

echo
echo "DBOM installation completed."

CONFIG_SCHEME="$(awk -F " = " '/^https = / {print ($2 == "true" ? "https" : "http")}' "$CONFIG_FILE")"
CONFIG_HOST="$(awk -F " = " '/^host = / {print $2}' "$CONFIG_FILE")"
CONFIG_HOSTNAME="$(awk -F " = " '/^hostname = / {print $2}' "$CONFIG_FILE")"
CONFIG_PORT="$(awk -F " = " '/^port = / {print $2}' "$CONFIG_FILE")"

# Display the node hostname when the web service listens on all interfaces.
if [[ "$CONFIG_HOST" == "0.0.0.0" || "$CONFIG_HOST" == "::" ]]; then
    CONFIG_DISPLAY_HOST="${CONFIG_HOSTNAME:-configured-host}"
else
    CONFIG_DISPLAY_HOST="$CONFIG_HOST"
fi

echo "Web interface: ${CONFIG_SCHEME:-https}://${CONFIG_DISPLAY_HOST}:${CONFIG_PORT:-9006}/"
echo "The existing orchestration configuration and existing DBOM settings were not overwritten."
echo "Installation manifest: $STATE_FILE"
echo "Review $CONFIG_FILE if this is an upgrade."
echo "The Proxmox pve-guests.service vendor unit was not modified."
