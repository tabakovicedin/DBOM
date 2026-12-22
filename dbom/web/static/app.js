
let csrfToken = null;
let authenticatedUser = null;

let configuration = null;
let primaryDependency = null;
let dependencyEntries = [];

let selectedId = null;
let draggedId = null;

let dirty = false;

let runtimeStatus = null;
let statusPollTimer = null;
let statusRequestInProgress = false;


function element(id) {
    return document.getElementById(id);
}


function createElement(tag, className, text = "") {
    const node = document.createElement(tag);

    if (className) node.className = className;
    if (text !== "") node.textContent = text;

    return node;
}


function setEmptyState(title, message) {
    const empty = element("configuration-empty");

    empty.replaceChildren(
        createElement("div", "empty-state-icon", "▤"),
        createElement("h2", "", title),
        createElement("p", "", message)
    );

    empty.hidden = false;
    element("dependency-details").hidden = true;
    element("breadcrumb-name").textContent = "No selection";
}


function showMessage(id, message, error = false) {
    const node = element(id);

    if (!node) return;

    node.textContent = message;
    node.classList.toggle("error", error);
}


function markDirty() {
    dirty = true;

    const button = element("save-dependency-button");
    if (button) button.disabled = false;

    const globalButton = element("save-global-button");
    if (globalButton) globalButton.disabled = false;

    showMessage("dependency-save-message", "Unsaved changes");
    showMessage("global-save-message", "Unsaved changes");
}


function clearDirty() {
    dirty = false;

    element("save-dependency-button").disabled = true;
    element("save-global-button").disabled = true;

    showMessage("dependency-save-message", "");
    showMessage("global-save-message", "");
}


function showLogin() {
    stopRuntimeStatusPolling();

    element("login-view").hidden = false;
    element("app-shell").hidden = true;

    csrfToken = null;
    authenticatedUser = null;
}


function showDashboard() {
    element("login-view").hidden = true;
    element("app-shell").hidden = false;

    element("authenticated-user").textContent =
        authenticatedUser || "";
}


async function apiRequest(url, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = new Headers(options.headers || {});

    const stateChanging = ["POST", "PUT", "PATCH", "DELETE"].includes(method);

    if (stateChanging && url !== "/api/login") {
        if (!csrfToken) {
            throw new Error("CSRF token unavailable. Please log in again.");
        }

        headers.set("X-DBOM-CSRF", csrfToken);
    }

    let response;

    try {
        response = await fetch(url, {
            ...options,
            method,
            headers,
            credentials: "same-origin"
        });
    } catch {
        throw new Error("Unable to connect to the DBOM server.");
    }

    if (response.status === 401 && url !== "/api/login") {
        showLogin();
    }

    const contentType = response.headers.get("content-type") || "";

    const result = contentType.includes("application/json")
        ? await response.json()
        : await response.text();

    if (!response.ok) {
        const message = typeof result === "object"
            ? result.detail || `Request failed with HTTP ${response.status}`
            : result;

        throw new Error(message);
    }

    return result;
}


let runtimeDisplayTimer = null;


function stopRuntimeStatusPolling() {
    if (statusPollTimer !== null) {
        clearInterval(statusPollTimer);
        statusPollTimer = null;
    }

    if (runtimeDisplayTimer !== null) {
        clearInterval(runtimeDisplayTimer);
        runtimeDisplayTimer = null;
    }

    runtimeStatus = null;
    statusRequestInProgress = false;

    updateRuntimeDisplay();
}


function formatWaitingTime(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) {
        return "—";
    }

    const total = Math.floor(seconds);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const remainingSeconds = total % 60;

    return [hours, minutes, remainingSeconds]
        .map(value => String(value).padStart(2, "0"))
        .join(":");
}


function updateRuntimeDisplay() {
    const status = runtimeStatus;

    const stateElement = element("runtime-state");
    const messageElement = element("runtime-message");
    const waitingElement = element("runtime-waiting");
    const successElement = element("runtime-last-success");
    const indicator = document.querySelector(".runtime-indicator");

    if (!status) {
        stateElement.textContent = "NOT CONNECTED";
        messageElement.textContent =
            "Unable to retrieve DBOM runtime status.";
        waitingElement.textContent = "—";
        successElement.textContent = "—";

        if (indicator) {
            indicator.className = "runtime-indicator offline";
        }

        return;
    }

    const state = status.state || "idle";

    const stateLabels = {
        idle: "IDLE",
        starting: "STARTING",
        waiting: "WAITING",
        ready: "READY",
        error: "ERROR",
        cancelled: "CANCELLED"
    };

    stateElement.textContent =
        stateLabels[state] || state.toUpperCase();
	stateElement.dataset.state = state;

    if (indicator) {
        indicator.className = `runtime-indicator ${state}`;
    }

    let message = status.message || "No runtime information available.";

    if (status.current_dependency) {
        const operationLabels = {
            guest_start: "Starting guest",
            health_check: "Checking service readiness"
        };

        const operation =
            operationLabels[status.operation] ||
            status.operation ||
            "Processing";

        message += ` · ${status.current_dependency} · ${operation}`;
    }

    messageElement.textContent = message;

    if (status.waiting_since !== null &&
        status.waiting_since !== undefined) {

        const elapsed = Math.max(
            0,
            Math.floor(Date.now() / 1000 - status.waiting_since)
        );

        waitingElement.textContent = formatWaitingTime(elapsed);

    } else {
        waitingElement.textContent = "—";
    }

    successElement.textContent =
        status.last_successful_dependency || "—";
}


async function loadRuntimeStatus() {
    if (statusRequestInProgress || !csrfToken) return;

    statusRequestInProgress = true;

    try {
        const result = await apiRequest("/api/status");

        runtimeStatus = result.status;

        updateDependencyIndicators();
        updateRuntimeDisplay();

    } catch (error) {
        console.warn(
            "Could not retrieve DBOM runtime status:",
            error.message
        );

    } finally {
        statusRequestInProgress = false;
    }
}


function startRuntimeStatusPolling() {
    stopRuntimeStatusPolling();

    loadRuntimeStatus();

    statusPollTimer = setInterval(
        loadRuntimeStatus,
        2000
    );

    runtimeDisplayTimer = setInterval(
        updateRuntimeDisplay,
        1000
    );
}


function updateDependencyIndicators() {
    const dependencies = runtimeStatus?.dependencies || [];

    document.querySelectorAll(
        ".status-dot[data-status-name]"
    ).forEach(dot => {
        const name = dot.dataset.statusName;
        const type = dot.dataset.statusType;
        const vmid = dot.dataset.statusVmid;

        const statusEntry = dependencies.find(dependency =>
            dependency.name === name &&
            dependency.dependency_type === type &&
            String(dependency.vmid ?? "") === vmid
        );

        let status = statusEntry?.status || "offline";

        if (!["offline", "running", "ready"].includes(status)) {
            status = "offline";
        }

        dot.className = `status-dot ${status}`;

        const descriptions = {
            offline: "Offline",
            running: "Guest running, service not ready",
            ready: "Service ready"
        };

        dot.title = descriptions[status];
        dot.setAttribute("aria-label", descriptions[status]);
    });
}


async function checkSession() {
    try {
        const session = await apiRequest("/api/session");

        csrfToken = session.csrf_token;
        authenticatedUser = session.username;

        showDashboard();
        await loadConfiguration();

        startRuntimeStatusPolling();

        return true;

    } catch (error) {
        if (csrfToken) {
            showDashboard();
            showConfigurationError(error.message);
            return true;
        }

        showLogin();
        return false;
    }
}


async function login(username, password, realm = "pam") {
    const result = await apiRequest("/api/login", {
        method: "POST",
        headers: {
            "Content-Type": "application/json"
        },
        body: JSON.stringify({ username, password, realm })
    });

    if (!result.authenticated) {
        throw new Error("Authentication failed.");
    }

    const sessionValid = await checkSession();

    if (!sessionValid) {
        throw new Error("Could not establish a DBOM session.");
    }

    return result;
}


async function logout() {
    await apiRequest("/api/logout", { method: "POST" });

    stopRuntimeStatusPolling();

    configuration = null;
    primaryDependency = null;
    dependencyEntries = [];
    selectedId = null;
    dirty = false;

    showLogin();

    element("login-password").value = "";
    element("login-username").focus();
}


element("login-form").addEventListener("submit", async event => {
    event.preventDefault();

    const username = element("login-username").value.trim();
    const password = element("login-password").value;
    const realm = element("login-realm").value;

    const button = element("login-submit");
    const errorBox = element("login-error");

    errorBox.hidden = true;
    errorBox.textContent = "";

    button.disabled = true;
    button.textContent = "Signing in...";

    try {
        await login(username, password, realm);
        element("login-password").value = "";

    } catch (error) {
        errorBox.textContent = error.message;
        errorBox.hidden = false;

        element("login-password").value = "";
        element("login-password").focus();

    } finally {
        button.disabled = false;
        button.textContent = "Sign in";
    }
});


element("logout-button").addEventListener("click", async () => {
    const button = element("logout-button");

    if (dirty && !confirm("Discard unsaved changes and log out?")) {
        return;
    }

    button.disabled = true;

    try {
        await logout();

    } catch (error) {
        if (!csrfToken) {
            showLogin();
        } else {
            alert(`Logout failed: ${error.message}`);
        }

    } finally {
        button.disabled = false;
    }
});


function toggleTheme() {
    document.body.classList.toggle("light");
}

element("theme-toggle").addEventListener("click", toggleTheme);
element("login-theme-toggle").addEventListener("click", toggleTheme);


function defaultCheck() {
    return {
        type: "tcp",
        ip: "127.0.0.1",
        port: 80
    };
}


function defaultDependency() {
    return {
        name: "New dependency",
        type: "remote",
        check: defaultCheck()
    };
}


function defaultPrimaryDependency() {
    return {
        name: "Primary dependency",
        check: defaultCheck()
    };
}


function ensureConfiguration() {
    if (!configuration) {
        configuration = {
            schema_version: 1,
            enabled: false,
            dependencies: []
        };

        primaryDependency = null;
        dependencyEntries = [];
    }
}


async function loadConfiguration() {
    try {
        const result = await apiRequest("/api/config");

        if (!result.configured) {
            configuration = {
                schema_version: 1,
                enabled: false,
                dependencies: []
            };

            primaryDependency = null;
            dependencyEntries = [];
            selectedId = null;

            renderConfigurationState(false);
            return;
        }

        configuration = result.config;

        primaryDependency = configuration.primary_dependency || null;

        dependencyEntries = configuration.dependencies.map((dependency, index) => ({
            id: `dependency-${index}`,
            data: dependency
        }));

        selectedId = primaryDependency
            ? "primary"
            : dependencyEntries.length
                ? dependencyEntries[0].id
                : null;

        renderConfigurationState(true);

    } catch (error) {
        showConfigurationError(error.message);
    }
}


function showConfigurationError(message) {
    element("configuration-state").textContent = "CONFIGURATION ERROR";

    element("primary-dependency").replaceChildren();
    element("dependency-list").replaceChildren();

    element("global-settings").hidden = true;

    setEmptyState("Configuration error", message);
}


function renderConfigurationState(configured) {
    const state = element("configuration-state");

    if (!configured) {
        state.textContent = "NOT CONFIGURED";
    } else if (configuration.enabled && configuration.dependencies.length) {
        state.textContent = "ENABLED";
    } else if (configuration.enabled) {
        state.textContent = "INACTIVE";
    } else {
        state.textContent = "DISABLED";
    }

    element("configuration-empty").hidden = true;
    element("global-settings").hidden = false;

    element("configuration-enabled").value =
        String(configuration.enabled);

    renderDependencyTree();
    renderPrimaryAddButton();

    if (selectedId) {
        selectDependency(selectedId);
    } else {
        setEmptyState(
            "No dependencies configured",
            "Add a primary dependency or startup dependency to begin configuring DBOM."
        );
    }

    clearDirty();
}


function dependencyIcon(dependency, primary = false) {
    if (primary || dependency.type === "remote") return "⌂";

    return dependency.guest_type === "qemu" ? "▤" : "▧";
}


function dependencyDescription(dependency, primary = false) {
    if (primary || dependency.type === "remote") {
        return "Remote service";
    }

    return dependency.guest_type === "qemu"
        ? `QEMU VM · ${dependency.vmid}`
        : `LXC · ${dependency.vmid}`;
}


function createDependencyItem(id, dependency, primary = false) {
    const button = createElement(
        "button",
        `dependency-item${primary ? " primary" : ""}`
    );

    button.type = "button";
    button.dataset.id = id;

    if (!primary) button.draggable = true;

    if (id === selectedId) button.classList.add("selected");

    if (!primary) {
        button.append(createElement("span", "drag-handle", "⠿"));
    }

    const iconClass = primary || dependency.type === "remote"
        ? "item-icon gateway-icon"
        : dependency.guest_type === "qemu"
            ? "item-icon nas-icon"
            : "item-icon lxc-icon";

    button.append(
        createElement("span", iconClass, dependencyIcon(dependency, primary))
    );

    const content = createElement("span", "item-content");

    content.append(
        createElement("strong", "", dependency.name),
        createElement("small", "", dependencyDescription(dependency, primary))
    );

    button.append(content);

    const statusDot = createElement("span", "status-dot offline");

    statusDot.dataset.statusName = dependency.name;
    statusDot.dataset.statusType = primary ? "remote" : dependency.type;
    statusDot.dataset.statusVmid =
        !primary && dependency.type === "local"
            ? String(dependency.vmid ?? "")
            : "";

    statusDot.title = "Offline";
    statusDot.setAttribute("aria-label", "Offline");

    button.append(statusDot);

    if (primary) {
        button.append(createElement("span", "lock-icon", "⌑"));
    }

    button.addEventListener("click", () => selectDependency(id));

    if (!primary) attachDragEvents(button);

    return button;
}


function renderDependencyTree() {
    const primaryContainer = element("primary-dependency");
    const dependencyContainer = element("dependency-list");

    primaryContainer.replaceChildren();
    dependencyContainer.replaceChildren();

    if (primaryDependency) {
        primaryContainer.append(
            createDependencyItem("primary", primaryDependency, true)
        );
    } else {
        primaryContainer.append(
            createElement("div", "empty-tree-message",
                "No primary dependency configured.")
        );
    }

    if (!dependencyEntries.length) {
        dependencyContainer.append(
            createElement("div", "empty-tree-message",
                "No startup dependencies configured.")
        );
    } else {
        dependencyEntries.forEach(entry => {
            dependencyContainer.append(
                createDependencyItem(entry.id, entry.data)
            );
        });
    }

    updateDependencyIndicators();
}


function renderPrimaryAddButton() {
    const container = element("primary-dependency");

    const existing = element("add-primary-button");
    if (existing) existing.remove();

    if (primaryDependency) return;

    const button = createElement(
        "button",
        "secondary-button",
        "+ Add primary dependency"
    );

    button.id = "add-primary-button";
    button.type = "button";

    button.addEventListener("click", addPrimaryDependency);

    container.append(button);
}


function selectDependency(id) {
    let dependency;
    let primary = false;

    if (id === "primary") {
        dependency = primaryDependency;
        primary = true;
    } else {
        const entry = dependencyEntries.find(item => item.id === id);
        dependency = entry?.data;
    }

    if (!dependency) return;

    selectedId = id;

    document.querySelectorAll(".dependency-item").forEach(item => {
        item.classList.toggle("selected", item.dataset.id === id);
    });

    element("configuration-empty").hidden = true;
    element("dependency-details").hidden = false;

    element("breadcrumb-name").textContent = dependency.name;
    element("detail-name").textContent = dependency.name;
    element("detail-description").textContent =
        primary
            ? "Primary dependency · Remote service"
            : dependencyDescription(dependency);

    element("detail-icon").textContent =
        dependencyIcon(dependency, primary);

    element("primary-notice").hidden = !primary;

    element("dependency-type").disabled = primary;
    element("dependency-type").value = primary
        ? "remote"
        : dependency.type;

    element("remove-dependency-button").textContent =
        primary ? "Remove primary dependency" : "Remove dependency";

    populateGeneralFields(dependency, primary);
    populateHealthCheckFields(dependency.check);
}


function populateGeneralFields(dependency, primary) {
    element("dependency-name").value = dependency.name || "";

    element("dependency-type").value =
        primary ? "remote" : dependency.type;

    const local = !primary && dependency.type === "local";

    element("guest-type-field").hidden = !local;
    element("vmid-field").hidden = !local;

    element("dependency-guest-type").value =
        dependency.guest_type || "qemu";

    element("dependency-vmid").value =
        dependency.vmid ?? "";
}


function updateGeneralFields() {
    const dependency = getSelectedDependency();
    if (!dependency) return;

    dependency.name = element("dependency-name").value.trim();

    if (selectedId !== "primary") {
        const type = element("dependency-type").value;

        if (type !== dependency.type) {
            dependency.type = type;

            if (type === "local") {
                dependency.guest_type = "qemu";
                dependency.vmid = 100;
            } else {
                delete dependency.guest_type;
                delete dependency.vmid;
            }
        }

        if (dependency.type === "local") {
            dependency.guest_type =
                element("dependency-guest-type").value;

            const vmid = element("dependency-vmid").value;
            dependency.vmid = vmid === "" ? null : Number(vmid);
        }
    }

    element("guest-type-field").hidden =
        selectedId === "primary" || dependency.type !== "local";

    element("vmid-field").hidden =
        selectedId === "primary" || dependency.type !== "local";

    updateSelectedHeading();
    markDirty();
}


function updateSelectedHeading() {
    const dependency = getSelectedDependency();
    if (!dependency) return;

    element("breadcrumb-name").textContent = dependency.name;
    element("detail-name").textContent = dependency.name;

    element("detail-description").textContent =
        selectedId === "primary"
            ? "Primary dependency · Remote service"
            : dependencyDescription(dependency);
}


function getSelectedDependency() {
    if (selectedId === "primary") return primaryDependency;

    return dependencyEntries.find(item => item.id === selectedId)?.data || null;
}


element("dependency-name").addEventListener("input", updateGeneralFields);
element("dependency-type").addEventListener("change", updateGeneralFields);
element("dependency-guest-type").addEventListener("change", updateGeneralFields);
element("dependency-vmid").addEventListener("input", updateGeneralFields);


function populateHealthCheckFields(check) {
    check = check || defaultCheck();

    element("health-check-type").value = check.type || "tcp";
    element("health-check-ip").value = check.ip || "";
    element("health-check-port").value = check.port ?? "";

    element("health-check-scheme").value = check.scheme || "http";
    element("health-check-path").value = check.path || "/";
    element("health-check-status").value =
        check.expected_status ?? 200;

    element("health-check-hostname").value = check.hostname || "";
    element("health-check-record").value = check.record_type || "A";
    element("health-check-expected").value =
        check.expected_value || "";

    updateHealthCheckVisibility();
}


function updateHealthCheckVisibility() {
    const type = element("health-check-type").value;

    const http = type === "http";
    const dns = type === "dns";
    const port = ["tcp", "smb", "http"].includes(type);

    element("health-check-port-field").hidden = !port;

    element("health-check-scheme-field").hidden = !http;
    element("health-check-path-field").hidden = !http;
    element("health-check-status-field").hidden = !http;

    element("health-check-hostname-field").hidden = !dns;
    element("health-check-record-field").hidden = !dns;
    element("health-check-expected-field").hidden = !dns;
}


function updateHealthCheck() {
    const dependency = getSelectedDependency();
    if (!dependency) return;

    const type = element("health-check-type").value;

    const check = {
        type,
        ip: element("health-check-ip").value.trim()
    };

    if (["tcp", "smb", "http"].includes(type)) {
        const port = element("health-check-port").value;
        check.port = port === "" ? null : Number(port);
    }

    if (type === "http") {
        check.scheme = element("health-check-scheme").value;
        check.path = element("health-check-path").value || "/";
        check.expected_status =
            Number(element("health-check-status").value || 200);
    }

    if (type === "dns") {
        check.hostname =
            element("health-check-hostname").value.trim();

        check.record_type = element("health-check-record").value;

        const expected =
            element("health-check-expected").value.trim();

        if (expected) check.expected_value = expected;
    }

    dependency.check = check;

    updateHealthCheckVisibility();
    markDirty();
}


[
    "health-check-type",
    "health-check-ip",
    "health-check-port",
    "health-check-scheme",
    "health-check-path",
    "health-check-status",
    "health-check-hostname",
    "health-check-record",
    "health-check-expected"
].forEach(id => {
    element(id).addEventListener(
        id === "health-check-type" ||
        id === "health-check-scheme" ||
        id === "health-check-record"
            ? "change"
            : "input",
        updateHealthCheck
    );
});


function addDependency() {
    ensureConfiguration();

    const id = `dependency-${Date.now()}`;

    dependencyEntries.push({
        id,
        data: defaultDependency()
    });

    selectedId = id;

    renderDependencyTree();
    renderPrimaryAddButton();
    selectDependency(id);

    markDirty();
}


function addPrimaryDependency() {
    ensureConfiguration();

    primaryDependency = defaultPrimaryDependency();
    selectedId = "primary";

    renderDependencyTree();
    renderPrimaryAddButton();
    selectDependency("primary");

    markDirty();
}


function removeSelectedDependency() {
    if (!selectedId) return;

    const primary = selectedId === "primary";

    const message = primary
        ? "Remove the primary dependency?"
        : "Remove this dependency?";

    if (!confirm(message)) return;

    if (primary) {
        primaryDependency = null;
    } else {
        dependencyEntries = dependencyEntries.filter(
            item => item.id !== selectedId
        );
    }

    selectedId = primary
        ? (dependencyEntries[0]?.id || null)
        : primaryDependency
            ? "primary"
            : (dependencyEntries[0]?.id || null);

    renderDependencyTree();
    renderPrimaryAddButton();

    if (selectedId) {
        selectDependency(selectedId);
    } else {
        setEmptyState(
            "No dependencies configured",
            "Add a primary dependency or startup dependency to begin configuring DBOM."
        );
    }

    markDirty();
}


element("add-dependency-button").addEventListener("click", addDependency);

element("remove-dependency-button").addEventListener(
    "click",
    removeSelectedDependency
);


element("configuration-enabled").addEventListener("change", () => {
    ensureConfiguration();

    configuration.enabled =
        element("configuration-enabled").value === "true";

    updateConfigurationStatus();
    markDirty();
});


function updateConfigurationStatus() {
    const state = element("configuration-state");

    if (configuration.enabled && dependencyEntries.length) {
        state.textContent = "ENABLED";
    } else if (configuration.enabled) {
        state.textContent = "INACTIVE";
    } else {
        state.textContent = "DISABLED";
    }
}


function buildConfiguration() {
    ensureConfiguration();

    const result = {
        schema_version: 1,
        enabled: configuration.enabled,
        dependencies: dependencyEntries.map(entry => entry.data)
    };

    if (primaryDependency) {
        result.primary_dependency = primaryDependency;
    }

    return result;
}


async function saveConfiguration() {
    const buttons = [
        element("save-dependency-button"),
        element("save-global-button")
    ];

    buttons.forEach(button => button.disabled = true);

    try {
        const config = buildConfiguration();

        const result = await apiRequest("/api/config", {
            method: "PUT",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({ config })
        });

        configuration = config;
        clearDirty();

        showMessage("dependency-save-message", result.message);
        showMessage("global-save-message", result.message);

        renderConfigurationState(true);

    } catch (error) {
        showMessage("dependency-save-message", error.message, true);
        showMessage("global-save-message", error.message, true);

        buttons.forEach(button => button.disabled = false);
    }
}


element("save-dependency-button").addEventListener(
    "click",
    saveConfiguration
);

element("save-global-button").addEventListener(
    "click",
    saveConfiguration
);


function attachDragEvents(button) {
    button.addEventListener("dragstart", event => {
        draggedId = button.dataset.id;

        button.classList.add("dragging");

        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", draggedId);
    });

    button.addEventListener("dragend", () => {
        button.classList.remove("dragging");

        document.querySelectorAll(".dependency-item").forEach(item => {
            item.classList.remove("drag-over");
        });

        draggedId = null;
    });

    button.addEventListener("dragover", event => {
        if (!draggedId || draggedId === button.dataset.id) return;

        event.preventDefault();
        button.classList.add("drag-over");
    });

    button.addEventListener("dragleave", () => {
        button.classList.remove("drag-over");
    });

    button.addEventListener("drop", event => {
        event.preventDefault();
        button.classList.remove("drag-over");

        const targetId = button.dataset.id;

        if (!draggedId || draggedId === targetId) return;

        const from = dependencyEntries.findIndex(
            item => item.id === draggedId
        );

        const to = dependencyEntries.findIndex(
            item => item.id === targetId
        );

        if (from < 0 || to < 0) return;

        const [moved] = dependencyEntries.splice(from, 1);
        dependencyEntries.splice(to, 0, moved);

        renderDependencyTree();

        if (selectedId) selectDependency(selectedId);

        markDirty();
    });
}


async function initialize() {
    await checkSession();
}

initialize();
