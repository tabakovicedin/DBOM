"""DBOM web application."""

import socket
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from starlette.requests import Request

from dbom.auth import authenticate, is_authorized, ProxmoxAuthError
from dbom.config import load_config
from dbom.config_writer import save_config, ConfigWriterError
from dbom.status import read_status
from dbom.validator import ConfigurationError, validate_configuration
from dbom.sessions import (
    SESSION_LIFETIME,
    create_session,
    get_session,
    delete_session,
    verify_csrf_token,
)

WEB_DIR = Path(__file__).resolve().parent

SESSION_COOKIE = "dbom_session"
CSRF_HEADER = "X-DBOM-CSRF"

app = FastAPI(
    title="DBOM",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.mount(
    "/static",
    StaticFiles(directory=WEB_DIR / "static"),
    name="static",
)

templates = Jinja2Templates(directory=WEB_DIR / "templates")


class LoginRequest(BaseModel):
    username: str
    password: str
    realm: str = "pam"


class ConfigSaveRequest(BaseModel):
    config: dict


def require_session(request: Request):
    """Return the current authenticated session."""

    session = get_session(request.cookies.get(SESSION_COOKIE))

    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated.",
        )

    return session


def require_csrf(request: Request):
    """Require a valid DBOM CSRF token."""

    session = require_session(request)

    token = request.headers.get(CSRF_HEADER)

    if not verify_csrf_token(session, token):
        raise HTTPException(
            status_code=403,
            detail="Invalid or missing CSRF token.",
        )

    return session


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "title": "DBOM",
            "hostname": socket.gethostname(),
        },
    )


@app.get("/api/health")
async def health():
    return {
        "application": "DBOM",
        "status": "online",
    }


@app.post("/api/login")
async def login(data: LoginRequest, response: Response):
    """Authenticate a user and establish a DBOM session."""

    try:
        auth = authenticate(
            data.username,
            data.password,
            data.realm,
        )

        if not is_authorized(auth["ticket"]):
            raise HTTPException(
                status_code=403,
                detail="Your Proxmox account is not authorized to use DBOM.",
            )

    except ProxmoxAuthError as exc:
        if str(exc) == "Invalid username or password.":
            raise HTTPException(
                status_code=401,
                detail="Invalid username or password.",
            ) from None

        raise HTTPException(
            status_code=502,
            detail="Could not complete authentication with Proxmox.",
        ) from None

    session_id, _ = create_session(
        username=auth["username"],
        proxmox_ticket=auth["ticket"],
        csrf_token=auth["CSRFPreventionToken"],
    )

    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        max_age=SESSION_LIFETIME,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )

    return {
        "authenticated": True,
        "username": auth["username"],
    }


@app.get("/api/session")
async def check_session(request: Request):
    """Check the current browser session and return its CSRF token."""

    session = require_session(request)

    return {
        "authenticated": True,
        "username": session.username,
        "csrf_token": session.dbom_csrf_token,
    }


@app.post("/api/logout")
async def logout(request: Request, response: Response):
    """Invalidate the current browser session."""

    require_csrf(request)

    session_id = request.cookies.get(SESSION_COOKIE)

    delete_session(session_id)

    response.delete_cookie(
        key=SESSION_COOKIE,
        path="/",
        httponly=True,
        secure=True,
        samesite="strict",
    )

    return {
        "authenticated": False,
        "message": "Logged out successfully.",
    }


@app.get("/api/config")
async def get_config(request: Request):
    """Return the validated DBOM configuration."""

    require_session(request)

    try:
        config = load_config()

    except ConfigurationError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"Configuration validation failed: {exc}",
        ) from None

    if config is None:
        return {
            "configured": False,
            "config": None,
        }

    return {
        "configured": True,
        "config": config.data,
    }


@app.get("/api/status")
async def get_runtime_status(request: Request):
    """Return the current DBOM runtime status."""

    require_session(request)

    return {
        "status": read_status(),
    }


@app.put("/api/config")
async def put_config(data: ConfigSaveRequest, request: Request):
    """Validate and save a complete DBOM configuration."""

    require_csrf(request)

    try:
        validate_configuration(data.config)

    except ConfigurationError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Configuration validation failed: {exc}",
        ) from None

    try:
        result = save_config(data.config)

    except ConfigWriterError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Could not save configuration: {exc}",
        ) from None

    return {
        "saved": True,
        "message": result["message"],
    }
