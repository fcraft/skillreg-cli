"""
Backend logic for sync and dashboard operations.

These functions are called directly from main.py handlers (no daemon needed).
"""
import os
import subprocess
import sys
import time
from pathlib import Path


def get_repo_root():
    """Resolve agent-skills repo root from env var or auto-detection."""
    from .api import get_agent_skills_root

    root = get_agent_skills_root()
    if not root:
        raise RuntimeError(
            "无法确定 agent-skills 仓库根目录\n"
            '  请设置环境变量 SKILLREG_AGENT_SKILLS_ROOT 或使用 skillreg server start --root'
        )
    return Path(root)


def _run_script(script_rel, args, repo_root):
    """Run a Python script from the infra/ directory."""
    script = Path(repo_root) / "infra" / script_rel
    if not script.is_file():
        raise RuntimeError(f"脚本未找到: {script}")
    return subprocess.run(
        [sys.executable, str(script)] + args,
        capture_output=True, text=True, cwd=str(repo_root),
    )


# ── Sync operations ──────────────────────────────────────────────────

def sync_skills(repo_root, dry_run=False, target=None):
    """Run infra/sync-skills.py to sync skills."""
    args = []
    if dry_run:
        args.append("--dry-run")
    if target:
        args.extend(["--target", target])
    result = _run_script("sync-skills.py", args, repo_root)
    return {
        "success": result.returncode == 0,
        "stdout": result.stdout.rstrip(),
        "stderr": result.stderr.rstrip() if result.stderr else None,
    }


def sync_status(repo_root):
    """Get skill sync status."""
    result = _run_script("sync-skills.py", ["--status"], repo_root)
    return {
        "success": result.returncode == 0,
        "stdout": result.stdout.rstrip(),
        "stderr": result.stderr.rstrip() if result.stderr else None,
    }


def sync_submodules(repo_root, dry_run=False, push=False):
    """Run infra/sync-submodules.py to sync all submodules."""
    args = []
    if dry_run:
        args.append("--dry-run")
    if push:
        args.append("--push")
    result = _run_script("sync-submodules.py", args, repo_root)
    return {
        "success": result.returncode == 0,
        "stdout": result.stdout.rstrip(),
        "stderr": result.stderr.rstrip() if result.stderr else None,
    }


# ── Dashboard operations ──────────────────────────────────────────────

DASHBOARD_PID_FILE = Path.home() / ".skillreg" / "dashboard.pid"
DASHBOARD_URL = os.environ.get("SKILLREG_DASHBOARD_URL", "http://localhost:17880")
DASHBOARD_STARTUP_WAIT = 5  # seconds to wait for dev server to start
BACKEND_HEALTH_URL = "http://localhost:3001/api/health"
BACKEND_STARTUP_WAIT = 10  # seconds to wait for backend to be ready


def dashboard_start(repo_root):
    """Start the dashboard (backend + frontend) in the background."""
    root_path = Path(repo_root)
    root_pkg = root_path / "package.json"
    if not root_pkg.is_file():
        raise RuntimeError(f"package.json 未找到: {root_path}")

    if dashboard_is_running():
        raise RuntimeError(
            "Dashboard 已在运行中\n"
            f"  使用 'skillreg dashboard stop' 停止"
        )

    log_file = Path.home() / ".skillreg" / "dashboard.log"
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with open(log_file, "w") as log:
        proc = subprocess.Popen(
            ["npm", "run", "dev"],
            cwd=str(root_path),
            stdout=log, stderr=log,
            start_new_session=True,
        )

    DASHBOARD_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    DASHBOARD_PID_FILE.write_text(str(proc.pid))

    return {
        "success": True,
        "pid": proc.pid,
        "log_file": str(log_file),
    }


def dashboard_stop():
    """Stop the dashboard dev server."""
    if not dashboard_is_running():
        raise RuntimeError("Dashboard 未在运行")

    pid = int(DASHBOARD_PID_FILE.read_text().strip())
    try:
        import signal
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    except OSError:
        pass

    DASHBOARD_PID_FILE.unlink(missing_ok=True)
    return {"success": True, "stopped_pid": pid}


def dashboard_is_running():
    """Check if the dashboard is currently running."""
    if not DASHBOARD_PID_FILE.is_file():
        return False
    try:
        pid = int(DASHBOARD_PID_FILE.read_text().strip())
        os.kill(pid, 0)
        return True
    except (ValueError, OSError):
        DASHBOARD_PID_FILE.unlink(missing_ok=True)
        return False


def dashboard_open(repo_root):
    """
    Open the dashboard in the system browser.
    Starts the dev server first if not already running.
    Ensures the backend is healthy before opening the browser.
    """
    if not dashboard_is_running():
        result = dashboard_start(repo_root)
        _wait_for_dashboard()
    else:
        result = {"pid": int(DASHBOARD_PID_FILE.read_text().strip())}

    # Ensure backend is healthy — restart if idle timeout killed it
    if not _check_backend_health():
        _restart_backend(repo_root)
        _wait_for_backend()

    _open_browser(DASHBOARD_URL)
    return {"success": True, "url": DASHBOARD_URL, "pid": result["pid"]}


def _wait_for_dashboard():
    """Wait for the dashboard dev server to be reachable."""
    import urllib.request
    import urllib.error

    deadline = time.time() + DASHBOARD_STARTUP_WAIT
    while time.time() < deadline:
        try:
            urllib.request.urlopen(DASHBOARD_URL, timeout=1)
            return
        except (urllib.error.URLError, OSError):
            time.sleep(0.5)


def _check_backend_health():
    """Check if the backend server is responding on its health endpoint."""
    import urllib.request
    import urllib.error
    try:
        urllib.request.urlopen(BACKEND_HEALTH_URL, timeout=2)
        return True
    except Exception:
        return False


def _restart_backend(repo_root):
    """Start the backend server directly if it's not running."""
    server_dir = Path(repo_root) / "server"
    env = os.environ.copy()
    env["SERVER_IDLE_SHUTDOWN"] = "false"
    subprocess.Popen(
        ["node", "index.js"],
        cwd=str(server_dir),
        env=env,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait_for_backend(timeout=BACKEND_STARTUP_WAIT):
    """Wait for backend to become healthy."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _check_backend_health():
            return True
        time.sleep(0.5)
    return False


def _open_browser(url):
    """Open a URL in the system browser."""
    import webbrowser
    webbrowser.open(url)
