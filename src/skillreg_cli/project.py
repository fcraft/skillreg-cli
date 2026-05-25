"""
Local project registry for grouping sync target directories.

Stored at ~/.skillreg/projects.json — never committed to repo.
Each project is a named group of target paths (business repo clones).
"""
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

REGISTRY_PATH = Path.home() / ".skillreg" / "projects.json"


def _default_registry():
    return {"projects": {}}


def load_registry():
    """Read ~/.skillreg/projects.json, return default if missing or corrupt."""
    if not REGISTRY_PATH.is_file():
        return _default_registry()
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        if "projects" not in data:
            data["projects"] = {}
        return data
    except (json.JSONDecodeError, ValueError):
        return _default_registry()


def save_registry(data):
    """Write registry to disk."""
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def create_project(name, targets):
    """Create a new project with target directories. Returns the project dict."""
    registry = load_registry()
    project_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    entry = {
        "id": project_id,
        "name": name,
        "targets": [str(Path(t).expanduser()) for t in targets],
        "created_at": now,
    }
    registry["projects"][project_id] = entry
    save_registry(registry)
    return entry


def add_target(project_id, path):
    """Add a target directory to an existing project."""
    registry = load_registry()
    if project_id not in registry["projects"]:
        raise ValueError(f"Project not found: {project_id}")
    resolved = str(Path(path).expanduser())
    targets = registry["projects"][project_id].setdefault("targets", [])
    if resolved not in targets:
        targets.append(resolved)
    save_registry(registry)
    return registry["projects"][project_id]


def remove_target(project_id, path):
    """Remove a target directory from a project."""
    registry = load_registry()
    if project_id not in registry["projects"]:
        raise ValueError(f"Project not found: {project_id}")
    resolved = str(Path(path).expanduser())
    targets = registry["projects"][project_id].get("targets", [])
    if resolved in targets:
        targets.remove(resolved)
    save_registry(registry)
    return registry["projects"][project_id]


def get_project(project_id):
    """Get a project by ID."""
    registry = load_registry()
    return registry["projects"].get(project_id)


def get_project_by_name(name):
    """Find a project by name (case-insensitive). Returns (id, entry) or (None, None)."""
    registry = load_registry()
    for pid, entry in registry["projects"].items():
        if entry.get("name", "").lower() == name.lower():
            return pid, entry
    return None, None


def list_projects():
    """Return all projects as a list."""
    registry = load_registry()
    return list(registry["projects"].values())


def delete_project(project_id):
    """Remove a project by ID."""
    registry = load_registry()
    if project_id not in registry["projects"]:
        raise ValueError(f"Project not found: {project_id}")
    del registry["projects"][project_id]
    save_registry(registry)


def resolve_targets(project_name=None, all_projects=False):
    """Return list of target paths to sync to.

    Args:
        project_name: Sync to all targets in this named project.
        all_projects: Sync to targets from ALL projects.

    Returns list of (project_name, target_path) tuples.
    """
    registry = load_registry()
    results = []
    for entry in registry["projects"].values():
        name = entry.get("name", entry.get("id", "unknown"))
        if all_projects or (project_name and name.lower() == (project_name or "").lower()):
            for t in entry.get("targets", []):
                results.append((name, t))
    if project_name and not results:
        raise ValueError(f"Project not found: {project_name}")
    return results
