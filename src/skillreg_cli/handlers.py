"""
Request handlers for the skillreg daemon.

Each handler receives (params: dict, repo_root: Path) and returns a response dict.
"""
import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path


def handle_ping(params, repo_root):
    """Health check."""
    return {
        "success": True,
        "data": {
            "agent_skills_root": str(repo_root),
            "timestamp": datetime.now().isoformat(),
        },
    }


def handle_shutdown(params, repo_root):
    """Graceful shutdown."""
    return {"success": True, "data": {"message": "shutting down"}}


def handle_register(params, repo_root):
    """
    Register an external skill into agent-skills.

    params:
        source_path (str): Path to the skill directory
        force (bool): Overwrite existing skill if name conflicts
    """
    source_path = params.get("source_path")
    if not source_path:
        return {"success": False, "error": "missing source_path parameter"}
    source_path = Path(source_path).expanduser().resolve()
    force = params.get("force", False)

    # Validate source
    if not source_path.is_dir():
        return {"success": False, "error": f"source path is not a directory: {source_path}"}

    skill_md = source_path / "SKILL.md"
    if not skill_md.is_file():
        return {"success": False, "error": f"no SKILL.md found in {source_path}"}

    # Parse skill name from frontmatter
    content = skill_md.read_text(encoding="utf-8")
    name = _parse_skill_name(content)
    if not name:
        return {"success": False, "error": "SKILL.md frontmatter must contain a 'name' field"}

    if not _is_valid_skill_name(name):
        return {
            "success": False,
            "error": f"invalid skill name '{name}': must match [A-Za-z0-9][A-Za-z0-9_-]*",
        }

    # Determine target path
    target_dir = repo_root / "skills" / name
    if target_dir.exists():
        if not force:
            return {
                "success": False,
                "error": f"skill '{name}' already exists at {target_dir}. Use force=True to overwrite.",
            }
        shutil.rmtree(target_dir)

    # Copy files
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    files_copied = _copy_skill_files(source_path, target_dir)

    # Update sync-skills.json
    _update_sync_skills_register(repo_root, name)

    # Git commit
    commit = _git_commit(repo_root, f"skillreg: register '{name}' from {source_path}")

    # Regenerate dashboard data so the new skill is visible
    _regenerate_dashboard_data(repo_root)

    return {
        "success": True,
        "data": {
            "name": name,
            "skill_path": f"skills/{name}",
            "commit": commit,
            "files_copied": files_copied,
        },
    }


def handle_convert(params, repo_root):
    """
    Convert a file skill in skills/ to a git submodule in repos/.

    params:
        name (str): Skill name to convert
    """
    name = params.get("name")
    if not name:
        return {"success": False, "error": "missing name parameter"}

    if not _is_valid_skill_name(name):
        return {
            "success": False,
            "error": f"invalid skill name '{name}': must match [A-Za-z0-9][A-Za-z0-9_-]*",
        }

    # Locate source skill
    source_skill_dir = repo_root / "skills" / name
    if not source_skill_dir.is_dir():
        return {"success": False, "error": f"skill '{name}' not found at {source_skill_dir}"}

    skill_md = source_skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return {"success": False, "error": f"no SKILL.md found for skill '{name}'"}

    # Check that repo doesn't already exist
    repo_name = f"{name}-cli"
    target_repo_dir = repo_root / "repos" / repo_name
    if target_repo_dir.exists():
        return {"success": False, "error": f"repo already exists at {target_repo_dir}"}

    # Read original SKILL.md for frontmatter
    content = skill_md.read_text(encoding="utf-8")
    frontmatter = _parse_frontmatter(content)

    # Prepare template structure
    target_repo_dir.parent.mkdir(parents=True, exist_ok=True)
    _create_cli_template(target_repo_dir, name, frontmatter)

    # Move original files to skill dir inside the new repo
    skill_target = target_repo_dir / "skill" / name
    skill_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source_skill_dir), str(skill_target))

    # Rename skill target directory (skills/<name> is now moved)
    # The source_skill_dir no longer exists

    # git init and commit in the new repo
    _git_init_commit(target_repo_dir, f"init: {name} skill (converted from skills/)")

    # Update sync-skills.json
    _update_sync_skills_convert(repo_root, name)

    # Update .submodules.json
    _update_submodules_convert(repo_root, repo_name)

    # Regenerate dashboard data
    _regenerate_dashboard_data(repo_root)

    return {
        "success": True,
        "data": {
            "name": name,
            "repo_path": f"repos/{repo_name}",
            "skill_path": f"repos/{repo_name}/skill/{name}",
        },
    }


def handle_list(params, repo_root):
    """
    List skills registered in agent-skills.

    Returns skills from both skills/ and repos/ directories.
    """
    skills = []

    # Scan skills/ directory
    skills_dir = repo_root / "skills"
    if skills_dir.is_dir():
        for entry in sorted(skills_dir.iterdir()):
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                skill_md = entry / "SKILL.md"
                content = skill_md.read_text(encoding="utf-8")
                fm = _parse_frontmatter(content)
                skills.append({
                    "name": entry.name,
                    "path": f"skills/{entry.name}",
                    "type": "file",
                    "description": fm.get("description", ""),
                })

    # Scan repos/ directory for Skill+CLI repos
    repos_dir = repo_root / "repos"
    if repos_dir.is_dir():
        for entry in sorted(repos_dir.iterdir()):
            if entry.is_dir():
                _scan_repo_skills(entry, skills, repo_root)

    return {"success": True, "data": {"skills": skills}}


# ── helpers ──────────────────────────────────────────────────────────

def _parse_skill_name(content):
    """Extract skill name from SKILL.md frontmatter."""
    fm = _parse_frontmatter(content)
    return fm.get("name", "")


def _parse_frontmatter(content):
    """Parse YAML frontmatter."""
    match = re.match(r"^---\n([\s\S]*?)\n---", content)
    if not match:
        return {}
    frontmatter = {}
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        frontmatter[key.strip()] = value.strip().strip('"\'')
    return frontmatter


def _is_valid_skill_name(name):
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name))


def _copy_skill_files(source, dest):
    """Copy all skill files from source to dest. Returns count of files copied."""
    count = 0
    dest.mkdir(parents=True, exist_ok=True)
    for root, dirs, files in os.walk(source):
        # Skip excluded dirs
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__",)]
        rel_root = Path(root).relative_to(source)
        for fname in files:
            if fname.startswith(".") and fname != ".gitignore":
                continue
            src_file = Path(root) / fname
            dst_file = dest / rel_root / fname
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            count += 1
    return count


def _update_sync_skills_register(repo_root, name):
    """Add a new skill source to sync-skills.json."""
    config_path = repo_root / "infra" / "sync-skills.json"
    if not config_path.is_file():
        return

    config = json.loads(config_path.read_text(encoding="utf-8"))
    # If the config doesn't use explicit sources, full-scan discovery will
    # automatically pick up the new skill — no update needed.
    if "sources" not in config:
        return

    sources = config.get("sources", [])
    skill_path = f"skills/{name}"

    # Check if already registered
    for src in sources:
        if src.get("path") == skill_path:
            return  # Already registered

    sources.append({"path": skill_path, "mode": "skill"})
    config["sources"] = sources
    _write_json(config_path, config)


def _update_sync_skills_convert(repo_root, name):
    """Update sync-skills.json after convert: remove skills/<name>, add repos/<name>-cli/skill."""
    config_path = repo_root / "infra" / "sync-skills.json"
    if not config_path.is_file():
        return

    config = json.loads(config_path.read_text(encoding="utf-8"))
    sources = config.get("sources", [])

    old_path = f"skills/{name}"
    new_path = f"repos/{name}-cli/skill"

    # Remove old skill path
    sources = [s for s in sources if s.get("path") != old_path]

    # Add new repo skill path if not already present
    if not any(s.get("path") == new_path for s in sources):
        sources.append({"path": new_path, "mode": "scan"})

    config["sources"] = sources
    _write_json(config_path, config)


def _update_submodules_convert(repo_root, repo_name):
    """Add a new submodule entry to .submodules.json."""
    config_path = repo_root / ".submodules.json"
    if not config_path.is_file():
        return

    config = json.loads(config_path.read_text(encoding="utf-8"))
    submodules = config.get("submodules", [])

    # Check if already registered
    repo_path = f"repos/{repo_name}"
    for sub in submodules:
        if sub.get("path") == repo_path:
            return

    submodules.append({
        "path": repo_path,
        "branch": "master",
        "description": f"{repo_name} Skill + CLI",
    })
    config["submodules"] = submodules
    _write_json(config_path, config)


def _create_cli_template(repo_dir, name, frontmatter):
    """Create the CLI template structure for a converted skill."""
    repo_dir.mkdir(parents=True, exist_ok=True)

    # pyproject.toml
    toml_content = f"""[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "{name}-cli"
version = "{frontmatter.get('version', '0.1.0')}"
description = "{frontmatter.get('description', f'{name} skill')}"
requires-python = ">=3.8"

[project.scripts]
{name} = "{name}_cli.main:main"
"""
    (repo_dir / "pyproject.toml").write_text(toml_content)

    # .gitignore
    gitignore = """__pycache__/
*.egg-info/
dist/
build/
*.pyc
*.pyo
.DS_Store
"""
    (repo_dir / ".gitignore").write_text(gitignore)

    # src/<name>_cli/__init__.py
    src_dir = repo_dir / "src" / f"{name}_cli"
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "__init__.py").write_text(f'__version__ = "{frontmatter.get("version", "0.1.0")}"\n')

    # src/<name>_cli/main.py (stub — will be filled in by the user/agent)
    main_content = f'''"""CLI entry point for {name}."""
import argparse
import sys


def main():
    parser = argparse.ArgumentParser(
        prog="{name}",
        description="{frontmatter.get("description", name + " CLI tool")}",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {{__import__('{name}_cli').__version__}}")
    args = parser.parse_args()
    print("TODO: implement {name} CLI", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
'''
    (src_dir / "main.py").write_text(main_content)


def _git_init_commit(repo_dir, message):
    """git init + git add + git commit in a directory."""
    subprocess.run(["git", "init"], cwd=repo_dir, capture_output=True, text=True)
    subprocess.run(["git", "add", "-A"], cwd=repo_dir, capture_output=True, text=True)
    result = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo_dir,
        capture_output=True,
        text=True,
    )
    return _get_head_commit(repo_dir)


def _git_commit(repo_root, message):
    """git add + git commit in the agent-skills repo."""
    subprocess.run(["git", "add", "-A"], cwd=repo_root, capture_output=True, text=True)
    result = subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        # Check if there's nothing to commit
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
        )
        if not status.stdout.strip():
            return _get_head_commit(repo_root)
        return None
    return _get_head_commit(repo_root)


def _get_head_commit(repo_dir):
    """Get the current HEAD commit hash."""
    result = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=repo_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0:
        return result.stdout.strip()
    return None


def _write_json(path, data):
    """Write JSON to file atomically."""
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def _scan_repo_skills(repo_entry, skills, repo_root):
    """Scan a repo directory for SKILL.md files and add to skills list."""
    for skill_dir in sorted(repo_entry.glob("skill/*")):
        if not skill_dir.is_dir():
            continue
        skill_md = skill_dir / "SKILL.md"
        if skill_md.is_file():
            content = skill_md.read_text(encoding="utf-8")
            fm = _parse_frontmatter(content)
            rel_path = str(skill_dir.relative_to(repo_root))
            skills.append({
                "name": skill_dir.name,
                "path": rel_path,
                "type": "submodule",
                "description": fm.get("description", ""),
            })


def _regenerate_dashboard_data(repo_root):
    """Regenerate dashboard/data.json after register/convert."""
    generate_script = repo_root / "dashboard" / "scripts" / "generate-data.js"
    if not generate_script.is_file():
        return
    subprocess.run(
        ["node", str(generate_script)],
        cwd=str(repo_root),
        capture_output=True, text=True,
    )

