"""
Marketplace operations for skillreg-cli.

Validate, generate, and publish marketplace.json for Claude Plugin Marketplace.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


MARKETPLACE_DIR = ".claude-plugin"
MARKETPLACE_FILE = "marketplace.json"
PLUGIN_FILE = "plugin.json"


def get_repo_root():
    """Resolve agent-skills repo root."""
    from .api import get_agent_skills_root

    root = get_agent_skills_root()
    if not root:
        raise RuntimeError(
            "无法确定 agent-skills 仓库根目录\n"
            "  请设置环境变量 SKILLREG_AGENT_SKILLS_ROOT 或使用 skillreg server start --root"
        )
    return Path(root)


# ── validate ────────────────────────────────────────────────────────


def validate(repo_root):
    """Validate marketplace.json structure and consistency."""
    errors = []
    warnings = []

    mp_dir = Path(repo_root) / MARKETPLACE_DIR
    mp_file = mp_dir / MARKETPLACE_FILE
    plugin_file = mp_dir / PLUGIN_FILE

    # 1. Check files exist
    if not mp_file.is_file():
        errors.append(f"缺少 {MARKETPLACE_DIR}/{MARKETPLACE_FILE}")
        return {"success": False, "errors": errors, "warnings": warnings}

    if not plugin_file.is_file():
        warnings.append(f"缺少 {MARKETPLACE_DIR}/{PLUGIN_FILE}（主 plugin 清单）")

    # 2. Parse JSON
    try:
        with open(mp_file) as f:
            mp = json.load(f)
    except json.JSONDecodeError as e:
        errors.append(f"marketplace.json JSON 语法错误: {e}")
        return {"success": False, "errors": errors, "warnings": warnings}

    # 3. Required fields
    for field in ("name", "owner", "plugins"):
        if field not in mp:
            errors.append(f"缺少必需字段: {field}")

    if errors:
        return {"success": False, "errors": errors, "warnings": warnings}

    # 4. Reserved names
    reserved = {"anthropic", "claude", "official", "anthropic-tools", "claude-plugins"}
    name = mp.get("name", "")
    for r in reserved:
        if r in name.lower():
            errors.append(f"marketplace 名称 '{name}' 包含保留字 '{r}'")

    # 5. Owner validation
    owner = mp.get("owner", {})
    if not owner.get("name"):
        errors.append("owner.name 为必需字段")

    # 6. Plugin entries
    plugins = mp.get("plugins", [])
    if not plugins:
        warnings.append("plugins 列表为空")

    seen_names = set()
    for i, plugin in enumerate(plugins):
        pname = plugin.get("name")
        if not pname:
            errors.append(f"plugins[{i}]: 缺少 name 字段")
            continue
        if pname in seen_names:
            errors.append(f"plugins[{i}]: 重复的 plugin 名称 '{pname}'")
        seen_names.add(pname)

        if "source" not in plugin:
            errors.append(f"plugins[{i}] ({pname}): 缺少 source 字段")
            continue

        source = plugin["source"]
        # Check relative path sources
        if isinstance(source, str) and source.startswith("./"):
            target = Path(repo_root) / source
            if not target.is_dir():
                errors.append(f"plugins[{i}] ({pname}): 相对路径 '{source}' 目录不存在")

        if not plugin.get("description"):
            warnings.append(f"plugins[{i}] ({pname}): 建议添加 description")

    # 7. Cross-check with skills/ directory
    skills_dir = Path(repo_root) / "skills"
    if skills_dir.is_dir():
        actual_skills = set()
        for skill_dir in skills_dir.iterdir():
            if skill_dir.is_dir() and (skill_dir / "SKILL.md").is_file():
                actual_skills.add(skill_dir.name)
        if actual_skills:
            # Check if there's a plugin pointing to "./" that would cover skills/
            has_root_plugin = any(
                isinstance(p.get("source"), str) and p["source"] in ("./", ".")
                for p in plugins
            )
            if not has_root_plugin:
                warnings.append(
                    f"skills/ 目录有 {len(actual_skills)} 个 skill，"
                    "但没有 plugin 使用相对路径 './' 引用它们"
                )

    # 8. Try claude plugin validate if available
    claude_result = _try_claude_validate(repo_root)
    if claude_result:
        if claude_result.get("passed"):
            pass  # Good
        elif claude_result.get("error"):
            warnings.append(f"claude plugin validate: {claude_result['error']}")

    return {
        "success": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def _try_claude_validate(repo_root):
    """Try running `claude plugin validate .` if available."""
    claude_bin = shutil.which("claude")
    if not claude_bin:
        return None
    try:
        result = subprocess.run(
            [claude_bin, "plugin", "validate", "."],
            capture_output=True, text=True, cwd=str(repo_root), timeout=30,
        )
        passed = "Validation passed" in result.stdout
        return {"passed": passed, "output": result.stdout.strip()}
    except (subprocess.TimeoutExpired, OSError) as e:
        return {"error": str(e)}


# ── generate ────────────────────────────────────────────────────────


def generate(repo_root, owner_name=None, owner_email=None, marketplace_name=None):
    """Generate marketplace.json from skills/ and repos/ directories."""
    mp_dir = Path(repo_root) / MARKETPLACE_DIR
    mp_file = mp_dir / MARKETPLACE_FILE

    # Load existing marketplace.json if present (preserve manual metadata)
    existing = {}
    if mp_file.is_file():
        try:
            with open(mp_file) as f:
                existing = json.load(f)
        except json.JSONDecodeError:
            pass

    # Resolve metadata
    name = marketplace_name or existing.get("name", "my-agent-skills")
    owner = existing.get("owner", {})
    if owner_name:
        owner["name"] = owner_name
    if owner_email:
        owner["email"] = owner_email
    metadata = existing.get("metadata", {})

    # Build plugins list
    plugins = []

    # 1. Core plugin (skills/ directory)
    skills_dir = Path(repo_root) / "skills"
    if skills_dir.is_dir():
        skill_names = []
        for d in sorted(skills_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                skill_names.append(d.name)
        if skill_names:
            # Read version from existing plugin.json
            version = "1.0.0"
            pj = mp_dir / PLUGIN_FILE
            if pj.is_file():
                try:
                    with open(pj) as f:
                        version = json.load(f).get("version", version)
                except (json.JSONDecodeError, KeyError):
                    pass

            plugins.append({
                "name": "agent-skills-core",
                "source": "./",
                "description": f"核心 skills 集合（{', '.join(skill_names)}）",
                "version": version,
                "category": "development",
                "keywords": skill_names[:5],
            })

    # 2. Submodule plugins (repos/ directory)
    repos_dir = Path(repo_root) / "repos"
    if repos_dir.is_dir():
        for repo_path in sorted(repos_dir.iterdir()):
            if not repo_path.is_dir():
                continue
            if repo_path.name == "third":
                continue  # Skip third-party managed repos
            if not (repo_path / ".git").exists():
                continue

            # Get remote URL
            remote_url = _get_remote_url(repo_path)
            if not remote_url:
                continue

            # Determine plugin name
            plugin_name = repo_path.name
            sub_plugin_json = repo_path / MARKETPLACE_DIR / PLUGIN_FILE
            if sub_plugin_json.is_file():
                try:
                    with open(sub_plugin_json) as f:
                        sub_data = json.load(f)
                    plugin_name = sub_data.get("name", plugin_name)
                except (json.JSONDecodeError, KeyError):
                    pass

            # Determine description
            description = _get_plugin_description(repo_path, plugin_name)

            # Build source based on URL
            source = _url_to_source(remote_url)

            # Read version
            version = _get_plugin_version(repo_path)

            entry = {
                "name": plugin_name,
                "source": source,
                "description": description,
            }
            if version:
                entry["version"] = version

            plugins.append(entry)

    # Assemble marketplace.json
    marketplace = {
        "name": name,
        "owner": owner,
    }
    if metadata:
        marketplace["metadata"] = metadata
    marketplace["plugins"] = plugins

    # Write
    mp_dir.mkdir(parents=True, exist_ok=True)
    with open(mp_file, "w") as f:
        json.dump(marketplace, f, indent=2, ensure_ascii=False)
        f.write("\n")

    return {
        "success": True,
        "path": str(mp_file),
        "plugin_count": len(plugins),
        "plugins": [p["name"] for p in plugins],
    }


def _get_remote_url(repo_path):
    """Get git remote origin URL for a repo."""
    try:
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            capture_output=True, text=True, cwd=str(repo_path),
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except OSError:
        pass
    return None


def _url_to_source(url):
    """Convert a git remote URL to marketplace source object."""
    # SSH: git@git.woa.com:user/repo.git
    # HTTPS: https://git.woa.com/user/repo.git
    # GitHub SSH: git@github.com:user/repo.git
    # GitHub HTTPS: https://github.com/user/repo.git

    github_match = re.match(
        r"(?:git@github\.com:|https://github\.com/)([^/]+/[^/]+?)(?:\.git)?$", url
    )
    if github_match:
        return {"source": "github", "repo": github_match.group(1), "ref": "main"}

    # Convert SSH to HTTPS for other hosts
    ssh_match = re.match(r"git@([^:]+):(.+?)(?:\.git)?$", url)
    if ssh_match:
        https_url = f"https://{ssh_match.group(1)}/{ssh_match.group(2)}.git"
        return {"source": "url", "url": https_url, "ref": "main"}

    # Already HTTPS
    if url.startswith("https://"):
        return {"source": "url", "url": url, "ref": "main"}

    return {"source": "url", "url": url, "ref": "main"}


def _get_plugin_description(repo_path, fallback_name):
    """Try to get plugin description from plugin.json or SKILL.md."""
    # Try plugin.json
    pj = repo_path / MARKETPLACE_DIR / PLUGIN_FILE
    if pj.is_file():
        try:
            with open(pj) as f:
                return json.load(f).get("description", fallback_name)
        except (json.JSONDecodeError, KeyError):
            pass

    # Try SKILL.md frontmatter
    for skill_md in repo_path.rglob("SKILL.md"):
        try:
            text = skill_md.read_text()
            m = re.search(r"^description:\s*[\"']?(.+?)[\"']?\s*$", text, re.MULTILINE)
            if m:
                desc = m.group(1).strip()
                if len(desc) > 100:
                    desc = desc[:97] + "..."
                return desc
        except OSError:
            pass

    return fallback_name


def _get_plugin_version(repo_path):
    """Try to get version from plugin.json or pyproject.toml."""
    pj = repo_path / MARKETPLACE_DIR / PLUGIN_FILE
    if pj.is_file():
        try:
            with open(pj) as f:
                v = json.load(f).get("version")
                if v:
                    return v
        except (json.JSONDecodeError, KeyError):
            pass

    pp = repo_path / "pyproject.toml"
    if pp.is_file():
        try:
            text = pp.read_text()
            m = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
            if m:
                return m.group(1)
        except OSError:
            pass

    return None


# ── publish ─────────────────────────────────────────────────────────


def publish(repo_root, plugin_name=None, bump="patch"):
    """Bump version and create git tag for a plugin.

    Args:
        repo_root: agent-skills repo root
        plugin_name: specific plugin to publish (None = all with version)
        bump: 'major', 'minor', or 'patch'
    """
    mp_file = Path(repo_root) / MARKETPLACE_DIR / MARKETPLACE_FILE
    if not mp_file.is_file():
        raise RuntimeError(f"缺少 {mp_file}，请先运行 generate")

    with open(mp_file) as f:
        mp = json.load(f)

    plugins = mp.get("plugins", [])
    published = []

    for plugin in plugins:
        pname = plugin.get("name", "")
        if plugin_name and pname != plugin_name:
            continue
        if "version" not in plugin:
            continue

        old_version = plugin["version"]
        new_version = _bump_version(old_version, bump)
        plugin["version"] = new_version

        # Also update plugin.json if it's the root plugin
        source = plugin.get("source")
        if isinstance(source, str) and source in ("./", "."):
            pj = Path(repo_root) / MARKETPLACE_DIR / PLUGIN_FILE
            if pj.is_file():
                try:
                    with open(pj) as f:
                        pj_data = json.load(f)
                    pj_data["version"] = new_version
                    with open(pj, "w") as f:
                        json.dump(pj_data, f, indent=2, ensure_ascii=False)
                        f.write("\n")
                except (json.JSONDecodeError, KeyError):
                    pass

        tag_name = f"{pname}--v{new_version}"
        published.append({
            "name": pname,
            "old_version": old_version,
            "new_version": new_version,
            "tag": tag_name,
        })

    # Write updated marketplace.json
    with open(mp_file, "w") as f:
        json.dump(mp, f, indent=2, ensure_ascii=False)
        f.write("\n")

    # Create git tags
    tags_created = []
    for p in published:
        try:
            subprocess.run(
                ["git", "tag", p["tag"]],
                capture_output=True, text=True, cwd=str(repo_root),
            )
            tags_created.append(p["tag"])
        except OSError:
            pass

    return {
        "success": True,
        "published": published,
        "tags_created": tags_created,
        "hint": "运行 `git push --tags` 推送标签" if tags_created else None,
    }


def _bump_version(version, bump="patch"):
    """Bump a semver version string."""
    parts = version.split(".")
    if len(parts) != 3:
        parts = ["0", "0", "0"]
    major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])

    if bump == "major":
        major += 1
        minor = 0
        patch = 0
    elif bump == "minor":
        minor += 1
        patch = 0
    else:
        patch += 1

    return f"{major}.{minor}.{patch}"
