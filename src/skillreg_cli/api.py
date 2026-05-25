"""
Client API for communicating with the agent-skills HTTP server.

Provides functions for sending HTTP requests and receiving responses,
as well as server lifecycle management (start/stop/status).
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path

from . import __version__

SKILLREG_DIR = Path.home() / ".skillreg"
PID_PATH = SKILLREG_DIR / "server.pid"
CONFIG_PATH = SKILLREG_DIR / "daemon.json"

DEFAULT_TIMEOUT = 30.0
_START_WAIT_SECONDS = 10.0
_STOP_WAIT_SECONDS = 2.0

SERVER_PORT = int(os.environ.get("SKILLREG_SERVER_PORT", os.environ.get("PORT", "3001")))
SERVER_URL = f"http://localhost:{SERVER_PORT}"

ENV_AGENT_SKILLS_ROOT = "SKILLREG_AGENT_SKILLS_ROOT"

# Method-to-endpoint mapping
_ENDPOINTS = {
    "register": ("POST", "/api/registry/register"),
    "convert": ("POST", "/api/registry/convert"),
    "list": ("GET", "/api/registry/list"),
    "ping": ("GET", "/api/health"),
    "shutdown": ("POST", "/api/shutdown"),
}


class ServerConnectionError(Exception):
    """Raised when the server is not running or unreachable."""
    pass


def http_request(method, params=None, timeout=DEFAULT_TIMEOUT):
    """
    Send an HTTP request to the server and return the JSON response.

    Raises ServerConnectionError if the server is not running or unreachable.

    Method mapping to endpoints:
        register -> POST /api/registry/register
        convert  -> POST /api/registry/convert
        list     -> GET  /api/registry/list
        ping     -> GET  /api/health
        shutdown -> POST /api/shutdown
    """
    if params is None:
        params = {}

    endpoint_info = _ENDPOINTS.get(method)
    if endpoint_info is None:
        raise ServerConnectionError(f"unknown method: {method}")

    http_method, endpoint = endpoint_info
    url = f"{SERVER_URL}{endpoint}"

    data = None
    if http_method == "GET":
        if params:
            query = urllib.parse.urlencode(params)
            url = f"{url}?{query}"
    else:
        data = json.dumps(params, ensure_ascii=False).encode("utf-8")

    headers = {}
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=http_method)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as e:
        reason = str(e.reason)
        if "Connection refused" in reason or "Errno 61" in reason:
            raise ServerConnectionError(f"server is not running (connection refused at {SERVER_URL})")
        raise ServerConnectionError(f"server connection error: {e}")
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8")
            return json.loads(body)
        except Exception:
            return {"success": False, "error": f"HTTP {e.code}: {e.reason}"}
    except TimeoutError:
        raise ServerConnectionError("request timed out")
    except Exception as e:
        raise ServerConnectionError(f"request failed: {e}")


def get_agent_skills_root():
    """Get the agent-skills root directory from env, server health check, daemon config, or by walking up."""
    env_root = os.environ.get(ENV_AGENT_SKILLS_ROOT)
    if env_root:
        return Path(env_root).expanduser()

    # Try asking the running server via health check
    try:
        response = http_request("ping", timeout=2.0)
        if response.get("status") == "ok" and response.get("repoRoot"):
            return Path(response["repoRoot"])
    except ServerConnectionError:
        pass

    # Fall back to old daemon config
    if CONFIG_PATH.is_file():
        try:
            config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            root = config.get("agent_skills_root")
            if root:
                return Path(root)
        except Exception:
            pass

    # Try to find agent-skills by walking up from current directory
    current = Path.cwd()
    for parent in [current] + list(current.parents):
        if (parent / ".submodules.json").is_file() and (parent / "infra" / "sync-skills.json").is_file():
            return parent

    return None


def is_server_running():
    """Check if the server is running by hitting the health endpoint."""
    try:
        response = http_request("ping", timeout=2.0)
        return response.get("status") == "ok"
    except ServerConnectionError:
        return False


def ensure_server_running(agent_skills_root=None):
    """
    Ensure the server is running, auto-starting it if needed.

    Returns True if server is running (or was started successfully).
    Raises RuntimeError if the server cannot be started.
    """
    # Check if already running
    if is_server_running():
        return True

    if agent_skills_root is None:
        agent_skills_root = get_agent_skills_root()

    if agent_skills_root is None:
        raise RuntimeError(
            "Cannot determine agent-skills root directory. "
            "Set SKILLREG_AGENT_SKILLS_ROOT or provide --root."
        )

    agent_skills_root = str(Path(agent_skills_root).expanduser().resolve())

    # Build path to server/index.js
    server_dir = Path(agent_skills_root) / "server"
    index_js = server_dir / "index.js"

    if not index_js.is_file():
        raise RuntimeError(f"server entry point not found: {index_js}")

    # Ensure SKILLREG_DIR exists
    SKILLREG_DIR.mkdir(parents=True, exist_ok=True)

    # Spawn the server process
    env = os.environ.copy()
    env["PORT"] = str(SERVER_PORT)
    proc = subprocess.Popen(
        ["node", str(index_js)],
        cwd=str(server_dir),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )

    # Write PID file (the server will overwrite with its own PID shortly)
    PID_PATH.write_text(str(proc.pid))

    # Wait up to _START_WAIT_SECONDS for server to be ready
    deadline = time.time() + _START_WAIT_SECONDS
    while time.time() < deadline:
        time.sleep(0.2)
        # Check if process exited immediately (likely an error)
        if proc.poll() is not None:
            raise RuntimeError(f"server process exited immediately (code {proc.returncode})")
        if is_server_running():
            return True

    # Last check: is process still alive?
    if proc.poll() is not None:
        raise RuntimeError(f"server process exited (code {proc.returncode})")

    return True


def stop_server():
    """Stop the server by sending a shutdown request. Force-kills if necessary after 2 seconds."""
    if not is_server_running():
        _force_cleanup()
        return True

    try:
        http_request("shutdown", timeout=3.0)
    except ServerConnectionError:
        # Server might have already exited
        pass

    # Wait for server to stop gracefully
    deadline = time.time() + _STOP_WAIT_SECONDS
    while time.time() < deadline:
        time.sleep(0.1)
        if not is_server_running():
            _force_cleanup()
            return True

    # Force kill if still running
    _force_kill()
    _force_cleanup()
    return True


def get_server_status():
    """Get server status information from the health endpoint."""
    if not is_server_running():
        return {"running": False}

    try:
        response = http_request("ping")
        return {
            "running": True,
            "agent_skills_root": response.get("repoRoot"),
            "timestamp": response.get("time"),
            "pid": response.get("pid"),
            "port": response.get("port"),
        }
    except Exception:
        return {"running": False}


def check_config():
    """Check environment configuration and return status dict."""
    server_running = is_server_running()
    agent_skills_root = get_agent_skills_root()

    return {
        "server_running": server_running,
        "agent_skills_root": str(agent_skills_root) if agent_skills_root else None,
        "version": __version__,
        "server_url": SERVER_URL,
        "pid_path": str(PID_PATH),
    }


def _force_cleanup():
    """Force cleanup of PID file if server is not responding."""
    try:
        PID_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def _force_kill():
    """Force kill the server process by reading the PID file."""
    if not PID_PATH.exists():
        return
    try:
        pid = int(PID_PATH.read_text().strip())
        os.kill(pid, signal.SIGTERM)
        time.sleep(0.5)
        # Escalate to SIGKILL if still alive
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    except (ValueError, OSError, ProcessLookupError):
        pass
