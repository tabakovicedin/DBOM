# DBOM – Dependent Boot Order Manager

DBOM is a dependency-aware startup manager for Proxmox VE, designed to overcome the limitations of Proxmox's built-in guest startup ordering.

In many environments, virtual machines and containers depend on services provided by other guests. Simply assigning startup orders does not guarantee that those services are actually available when dependent guests start.

DBOM addresses this by introducing service-based startup dependencies. It ensures that guests are started in the correct order and waits for required services to become available before proceeding with dependent guests.

The result is a more reliable and predictable startup process, particularly in environments where services are distributed across multiple virtual machines and containers.

## Features

### Service Health Checks

DBOM supports several types of health checks to verify that required services are operational:

- **TCP Port Check** – Verifies that a specified TCP port is accepting connections.
- **SMB Negotiation Check** – Verifies SMB connectivity and performs dialect negotiation.
- **HTTP/HTTPS Check** – Sends an HTTP or HTTPS request and validates the configured HTTP status code on the IP address.
- **DNS Check** – Verifies DNS availability, with optional FQDN resolution and expected-value validation.

### Dependency Management

- Starts Proxmox guests according to their defined dependencies.
- Waits for required services to become available before proceeding with dependent guests.
- Performs health checks every 2 seconds.
- Continues checking indefinitely until the required service becomes available.
- If a dependency fails to become available, DBOM remains active and continues checking rather than proceeding prematurely.

> **Implementation Note:** The current release uses an indefinite dependency-checking loop with a 2-second polling interval. DBOM continues checking until the required service becomes available. This behavior is subject to change in future releases.

## Configuration

DBOM dependencies are primarily managed through the web interface. No manual configuration is normally required.

### Web Interface

- Add and configure dependencies directly through the web UI.
- Define the health checks required for each dependency.
- Reorder dependencies using drag and drop in the sidebar.
- The primary dependency is always checked first and cannot be reordered.

### Dashboard Preview

![DBOM Web Interface](assets/dbom-dashboard.png)

### Configuration Files

DBOM uses JSON format for its dependency configuration, stored in:

`/etc/dbom.json`

Application-level settings, including session lifetime, are stored separately in:

`/etc/dbom/dbom.conf`

The web interface is the recommended method of configuration. Manual editing of the JSON configuration is also supported.

If the dependency configuration is edited manually, DBOM includes a validation command to check its validity:

```bash
/opt/dbom/bin/dbom validate
```

## Requirements

### Tested Environment

- Proxmox VE 9.3
- Standalone Proxmox node.

### Compatibility and Limitations

- Proxmox VE 9.3 is the only version currently tested. Compatibility with earlier versions has not yet been verified.
- DBOM is designed for standalone Proxmox installations.
- Cluster compatibility may be explored in future releases but is currently unsupported.
- Proxmox High Availability (HA) environments are not supported and are outside the project's scope.

### Important Configuration Requirement

DBOM integrates directly into Proxmox VE's native guest startup process through a pre-start hook.

For every guest managed by DBOM, the built-in **Start at boot** option must be disabled. This prevents Proxmox from starting those guests independently of DBOM's dependency management.

DBOM executes entirely within the pre-start phase. It checks the configured dependencies and waits until the required services become available. Once all dependency checks and guest startup operations are complete, DBOM hands control back to Proxmox, which continues its normal startup process.

> **Important:** If a required dependency is unavailable, DBOM continues checking indefinitely. Since this happens within Proxmox's startup process, the pre-start operation blocks and prevents subsequent guests from starting until the dependency becomes available.

## Installation

DBOM is distributed with an interactive installation script that handles deployment and initial configuration.

The package includes:

- `install.sh` – Installs and configures DBOM.
- `uninstall.sh` – Removes DBOM from the system.

### Preparing the package

After extracting the downloaded ZIP archive, navigate to the extracted DBOM directory and make the scripts executable:

```bash
cd /tmp/dbom/
chmod +x install.sh uninstall.sh
```

**Important:** Both scripts must be executed from the extracted package directory.

### Installing DBOM

Run the installation script with root privileges:

```bash
./install.sh
```

During installation, the script prompts for the following settings:

| Setting | Default | Description |
|---|---|---|
| Listening IP | `0.0.0.0` | IP address on which the web interface listens. |
| Listening port | `9006` | TCP port used by the web interface. |
| Proxmox API URL | `https://<Proxmox-FQDN>:8006/api2/json` | Automatically derived from the Proxmox node's FQDN. |
| SSL certificates | Proxmox certificates | Use Proxmox's existing SSL certificate and key, or provide custom certificate and key paths. |

The installer creates a dedicated system user named `dbom`, belonging to the `www-data` group. The account has no home directory and no interactive login shell.

### Uninstalling DBOM

The uninstall script supports two removal modes.

**Standard removal:**

```bash
./uninstall.sh
```

Removes DBOM while preserving its configuration files.

**Complete removal:**

```bash
./uninstall.sh --purge
```

Removes DBOM and its remaining configuration files from the system.

## Services and Web Interface

During installation, DBOM creates and configures two systemd services. Both services are enabled to start automatically at boot and are started immediately after installation.

### Service Architecture

DBOM separates the web application and configuration management into two services to maintain privilege separation.

- **DBOM Web Service** – Runs under the dedicated, unprivileged `dbom` system account. It provides the web application and does not require elevated system privileges.
- **DBOM Config Writer** – Handles configuration file modifications using atomic file operations. It runs with the permissions required to access and modify the DBOM configuration file and communicates with the web application through a local socket.

This separation ensures that the web application does not need elevated privileges to perform its normal operations, limiting privileged access to the dedicated configuration-writing service.

### Accessing the Web Interface

The DBOM web interface is available over HTTPS using the configured listening IP and port.

Default port: `9006`

Example:

`https://<Proxmox-IP>:9006`

The service starts automatically with the Proxmox host, making the web interface available without manual intervention.

### Authentication and Permissions

DBOM uses Proxmox VE's native authentication and ticket system.

Users log in to DBOM using the same username and password they use for the Proxmox web interface. DBOM does not maintain a separate set of user credentials.

The following Proxmox privileges are required:

- `Sys.Audit`
- `Sys.Modify`
- `VM.Audit`
- `VM.PowerMgmt`

Any Proxmox user granted these privileges should be able to authenticate and use DBOM. However, authentication with non-root accounts has not yet been independently tested.

### Session Management

- User sessions are maintained in memory and are not persistently stored.
- Session lifetime is configurable through `/etc/dbom/dbom.conf`.

## License

DBOM is licensed under the MIT License. See the included [LICENSE](LICENSE) file for details.