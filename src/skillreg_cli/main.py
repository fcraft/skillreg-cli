"""
CLI entry point for skillreg — Skill registration and conversion tool.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import __version__
from . import sync
from . import marketplace as mp
from . import project as proj
from .api import (
    ensure_server_running,
    stop_server,
    is_server_running,
    get_server_status,
    http_request,
    check_config,
    get_agent_skills_root,
    ServerConnectionError,
)


def main():
    parser = argparse.ArgumentParser(
        prog="skillreg",
        description="Skill 注册与转换工具 — 将外部目录的 skill 注册到 agent-skills 仓库",
        epilog="""\
examples:
  skillreg server start                    # 启动 server
  skillreg server status                   # 查看 server 状态
  skillreg register ./my-skill             # 注册外部 skill
  skillreg register ./my-skill --force     # 强制覆盖已存在的 skill
  skillreg convert my-skill                # 转换文件 skill 为 git 子仓
  skillreg list                            # 列出已注册 skills
  skillreg config                          # 环境检查
  skillreg sync skills --dry-run           # 预演 skill 同步
  skillreg sync skills --project <name>    # 同步到项目的所有目标
  skillreg sync skills --all-projects      # 同步到所有项目
  skillreg sync status                     # 查看同步状态
  skillreg sync submodules --dry-run       # 预演子仓库同步
  skillreg dashboard start                 # 启动看板
  skillreg dashboard stop                  # 停止看板
  skillreg dashboard open                  # 启动看板并在浏览器中打开
  skillreg project init --name <n> --targets <p1,p2>  # 创建项目
  skillreg project list                    # 列出所有项目
  skillreg marketplace validate              # 校验 marketplace.json
  skillreg marketplace generate              # 自动生成 marketplace.json
  skillreg marketplace publish               # 版本升级 + git tag
    """,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", help="子命令")

    # ── server ───────────────────────────────────────────────────────
    server_parser = subparsers.add_parser("server", help="管理 server 服务")
    _add_common(server_parser)
    server_sub = server_parser.add_subparsers(dest="server_command", help="server 操作")

    server_start = server_sub.add_parser("start", help="启动 server")
    server_start.add_argument("--root", help="agent-skills 仓库根目录")
    server_start.add_argument("--foreground", action="store_true", help="前台运行（调试用）")

    server_sub.add_parser("stop", help="停止 server")
    server_sub.add_parser("status", help="查看 server 状态")

    # ── register ─────────────────────────────────────────────────────
    register_parser = subparsers.add_parser("register", help="注册外部 skill")
    _add_common(register_parser)
    register_parser.add_argument("source_path", help="skill 目录路径")
    register_parser.add_argument("--force", action="store_true", help="覆盖已存在的同名 skill")

    # ── convert ──────────────────────────────────────────────────────
    convert_parser = subparsers.add_parser("convert", help="转换文件 skill 为 git 子仓")
    _add_common(convert_parser)
    convert_parser.add_argument("name", help="要转换的 skill 名称")

    # ── list ─────────────────────────────────────────────────────────
    list_parser = subparsers.add_parser("list", help="列出已注册 skills")
    _add_common(list_parser)

    # ── config ───────────────────────────────────────────────────────
    subparsers.add_parser("config", help="环境检查")

    # ── sync ──────────────────────────────────────────────────────────
    sync_parser = subparsers.add_parser("sync", help="同步 skills 和子仓库")
    sync_sub = sync_parser.add_subparsers(dest="sync_command", help="同步操作")
    sync_skills = sync_sub.add_parser("skills", help="同步 skills")
    sync_skills.add_argument("--dry-run", action="store_true", help="仅预览")
    sync_skills.add_argument("--target", help="目标目录")
    sync_skills.add_argument("--project", help="同步到指定项目的所有目标目录")
    sync_skills.add_argument("--all-projects", action="store_true", help="同步到所有项目的目标目录")
    sync_sub.add_parser("status", help="查看同步状态")
    sync_submodules = sync_sub.add_parser("submodules", help="同步子仓库")
    sync_submodules.add_argument("--dry-run", action="store_true", help="仅预览")
    sync_submodules.add_argument("--push", action="store_true", help="同步后 push")

    # ── project ────────────────────────────────────────────────────────
    project_parser = subparsers.add_parser("project", help="管理本地项目（多目标同步组）")
    project_sub = project_parser.add_subparsers(dest="project_command", help="项目操作")

    proj_init = project_sub.add_parser("init", help="创建项目")
    proj_init.add_argument("--name", required=True, help="项目名称")
    proj_init.add_argument("--targets", required=True, help="目标目录，逗号分隔")

    proj_add = project_sub.add_parser("add-target", help="添加目标目录到项目")
    proj_add.add_argument("project_id", help="项目 ID 或名称")
    proj_add.add_argument("--path", required=True, help="目标目录路径")

    proj_remove = project_sub.add_parser("remove-target", help="从项目移除目标目录")
    proj_remove.add_argument("project_id", help="项目 ID 或名称")
    proj_remove.add_argument("--path", required=True, help="目标目录路径")

    project_sub.add_parser("list", help="列出所有项目")

    proj_info = project_sub.add_parser("info", help="查看项目详情")
    proj_info.add_argument("project_id", help="项目 ID 或名称")

    proj_delete = project_sub.add_parser("delete", help="删除项目")
    proj_delete.add_argument("project_id", help="项目 ID 或名称")

    # ── dashboard ─────────────────────────────────────────────────────
    dashboard_parser = subparsers.add_parser("dashboard", help="管理看板")
    dashboard_sub = dashboard_parser.add_subparsers(dest="dashboard_command", help="看板操作")
    dashboard_sub.add_parser("start", help="启动看板")
    dashboard_sub.add_parser("stop", help="停止看板")
    dashboard_sub.add_parser("open", help="启动看板并在浏览器中打开（已启动则直接打开）")

    # ── marketplace ───────────────────────────────────────────────────
    mp_parser = subparsers.add_parser("marketplace", help="Claude Plugin Marketplace 管理")
    mp_sub = mp_parser.add_subparsers(dest="mp_command", help="marketplace 操作")
    mp_sub.add_parser("validate", help="校验 marketplace.json 合规性")
    mp_gen = mp_sub.add_parser("generate", help="从 skills/ + repos/ 生成 marketplace.json")
    mp_gen.add_argument("--name", help="marketplace 名称")
    mp_gen.add_argument("--owner", help="维护者名称")
    mp_gen.add_argument("--email", help="维护者邮箱")
    mp_pub = mp_sub.add_parser("publish", help="版本升级 + git tag")
    mp_pub.add_argument("--plugin", help="指定 plugin 名称（默认全部）")
    mp_pub.add_argument("--bump", choices=["major", "minor", "patch"], default="patch", help="版本升级类型")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 1

    try:
        if args.command == "server":
            return _handle_server(args)
        elif args.command == "register":
            return _handle_register(args)
        elif args.command == "convert":
            return _handle_convert(args)
        elif args.command == "list":
            return _handle_list(args)
        elif args.command == "config":
            return _handle_config(args)
        elif args.command == "sync":
            return _handle_sync(args)
        elif args.command == "dashboard":
            return _handle_dashboard(args)
        elif args.command == "marketplace":
            return _handle_marketplace(args)
        elif args.command == "project":
            return _handle_project(args)
    except ServerConnectionError as e:
        print(f"❌ 与 server 通信失败: {e}", file=sys.stderr)
        print('  请先运行 "skillreg server start" 启动 server', file=sys.stderr)
        return 1
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1

    return 0


# ── handlers ─────────────────────────────────────────────────────────

def _handle_server(args):
    if args.server_command == "start":
        return _server_start(args)
    elif args.server_command == "stop":
        return _server_stop()
    elif args.server_command == "status":
        return _server_status()
    else:
        print("❌ 请指定 server 操作: start, stop, status", file=sys.stderr)
        return 1


def _server_start(args):
    if args.foreground:
        root = args.root or str(get_agent_skills_root())
        if not root:
            print("❌ 无法确定 agent-skills 根目录", file=sys.stderr)
            print("  请设置 SKILLREG_AGENT_SKILLS_ROOT 或使用 --root", file=sys.stderr)
            return 1
        server_dir = Path(root) / "server"
        index_js = server_dir / "index.js"
        if not index_js.is_file():
            print(f"❌ Server 入口未找到: {index_js}", file=sys.stderr)
            return 1
        print(f"Server 前台运行 (agent-skills: {root})")
        subprocess.run(["node", str(index_js)], cwd=str(server_dir))
        return 0

    try:
        started = ensure_server_running(agent_skills_root=args.root)
        if started:
            status = get_server_status()
            root = status.get("agent_skills_root", "unknown")
            print(f"✅ Server 已启动 (agent-skills: {root})")
            return 0
        else:
            print("❌ Server 启动失败", file=sys.stderr)
            return 1
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


def _server_stop():
    ok = stop_server()
    if ok:
        print("✅ Server 已停止")
        return 0
    else:
        print("⚠️  Server 可能未完全停止，请手动检查")
        return 1


def _server_status():
    status = get_server_status()
    if status.get("running"):
        print(json.dumps(status, indent=2, ensure_ascii=False))
    else:
        print("Server 未运行")
    return 0


def _handle_register(args):
    from pathlib import Path as P
    params = {
        "sourcePath": str(P(args.source_path).resolve()),
        "force": args.force,
    }
    _ensure_server()
    response = http_request("register", params)
    return _print_response(response, "register")


def _handle_convert(args):
    params = {"name": args.name}
    _ensure_server()
    response = http_request("convert", params)
    return _print_response(response, "convert")


def _handle_list(args):
    _ensure_server()
    response = http_request("list")
    if response.get("success"):
        skills = response["data"]["skills"]
        if not skills:
            print("(no skills found)")
        else:
            print(f"{'NAME':<30} {'TYPE':<12} PATH")
            print("-" * 70)
            for s in skills:
                print(f"{s['name']:<30} {s['type']:<12} {s['path']}")
        return 0
    else:
        print(f"❌ {response.get('error', 'unknown error')}", file=sys.stderr)
        return 1


def _handle_config(args):
    cfg = check_config()
    print("skillreg-cli 环境检查\n")

    server_icon = "✅" if cfg["server_running"] else "❌"
    print(f"  Server 状态      {server_icon}  {'运行中' if cfg['server_running'] else '未运行'}")

    root_icon = "✅" if cfg["agent_skills_root"] else "❌"
    print(f"  Agent Skills     {root_icon}  {cfg['agent_skills_root'] or '未设置'}")

    print(f"\n  skillreg-cli     v{cfg['version']}")
    print(f"  Server URL        {cfg['server_url']}")
    print(f"  PID               {cfg['pid_path']}")

    if not cfg["agent_skills_root"]:
        print("\n设置方法：")
        print('  export SKILLREG_AGENT_SKILLS_ROOT="/path/to/agent-skills"')
        return 1

    if not cfg["server_running"]:
        print(f'\n  💡 运行 "skillreg server start" 启动 server')

    return 0


# ── helpers ──────────────────────────────────────────────────────────

def _add_common(parser):
    pass  # reserved for future shared arguments


def _ensure_server():
    if not is_server_running():
        ensure_server_running()
    if not is_server_running():
        raise ServerConnectionError("server is not running")


def _print_response(response, operation):
    if response.get("success"):
        data = response.get("data", {})
        print(f"✅ {operation} 成功")
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return 0
    else:
        print(f"❌ {operation} 失败: {response.get('error', 'unknown error')}", file=sys.stderr)
        return 1


# ── new handlers (sync / dashboard / project / submodule) ────────────

def _handle_sync(args):
    if not args.sync_command:
        print("❌ 请指定 sync 操作: skills, status, submodules", file=sys.stderr)
        return 1
    try:
        root = sync.get_repo_root()
        if args.sync_command == "skills":
            # Resolve project targets if --project or --all-projects specified
            extra_targets = []
            project_name = getattr(args, 'project', None)
            all_projects = getattr(args, 'all_projects', False)
            if project_name or all_projects:
                try:
                    extra_targets = proj.resolve_targets(
                        project_name=project_name, all_projects=all_projects
                    )
                except ValueError as e:
                    print(f"❌ {e}", file=sys.stderr)
                    return 1

            if extra_targets:
                # Sync to each project target
                success_count = 0
                total = len(extra_targets)
                for proj_name, target_path in extra_targets:
                    print(f"\n📦 项目: {proj_name} → {target_path}")
                    result = sync.sync_skills(root, dry_run=args.dry_run, target=target_path)
                    if result.get("stdout"):
                        print(result["stdout"])
                    if result.get("stderr"):
                        print(result["stderr"], file=sys.stderr)
                    if result["success"]:
                        success_count += 1
                print(f"\n✅ {success_count}/{total} 项目目标同步成功")
                return 0 if success_count == total else 1
            else:
                result = sync.sync_skills(root, dry_run=args.dry_run, target=args.target)
        elif args.sync_command == "status":
            result = sync.sync_status(root)
        elif args.sync_command == "submodules":
            result = sync.sync_submodules(root, dry_run=args.dry_run, push=args.push)
        else:
            print(f"❌ 未知 sync 操作: {args.sync_command}", file=sys.stderr)
            return 1
        if result.get("stdout"):
            print(result["stdout"])
        if result.get("stderr"):
            print(result["stderr"], file=sys.stderr)
        return 0 if result["success"] else 1
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


def _handle_dashboard(args):
    if not args.dashboard_command:
        print("❌ 请指定 dashboard 操作: start, stop, open", file=sys.stderr)
        return 1
    try:
        if args.dashboard_command == "start":
            root = sync.get_repo_root()
            result = sync.dashboard_start(root)
            print(f"✅ Dashboard 已启动 (PID: {result['pid']})")
            print(f"   日志: {result['log_file']}")
            return 0
        elif args.dashboard_command == "stop":
            result = sync.dashboard_stop()
            print(f"✅ Dashboard 已停止 (PID: {result['stopped_pid']})")
            return 0
        elif args.dashboard_command == "open":
            root = sync.get_repo_root()
            result = sync.dashboard_open(root)
            print(f"✅ Dashboard: {result['url']}")
            return 0
        else:
            print(f"❌ 未知 dashboard 操作: {args.dashboard_command}", file=sys.stderr)
            return 1
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


def _handle_marketplace(args):
    if not args.mp_command:
        print("❌ 请指定 marketplace 操作: validate, generate, publish", file=sys.stderr)
        return 1
    try:
        root = mp.get_repo_root()
        if args.mp_command == "validate":
            result = mp.validate(root)
            if result["errors"]:
                print("❌ 校验失败:\n")
                for e in result["errors"]:
                    print(f"  ✗ {e}")
            if result["warnings"]:
                print("\n⚠ 警告:\n")
                for w in result["warnings"]:
                    print(f"  ! {w}")
            if result["success"]:
                print("\n✅ marketplace.json 校验通过")
                return 0
            return 1
        elif args.mp_command == "generate":
            result = mp.generate(
                root,
                owner_name=args.owner,
                owner_email=args.email,
                marketplace_name=args.name,
            )
            print(f"✅ 已生成 {result['path']}")
            print(f"   包含 {result['plugin_count']} 个 plugins:")
            for name in result["plugins"]:
                print(f"     - {name}")
            return 0
        elif args.mp_command == "publish":
            result = mp.publish(root, plugin_name=args.plugin, bump=args.bump)
            if result["published"]:
                print("✅ 版本已更新:\n")
                for p in result["published"]:
                    print(f"  {p['name']}: {p['old_version']} → {p['new_version']}  (tag: {p['tag']})")
                if result.get("hint"):
                    print(f"\n  💡 {result['hint']}")
            else:
                print("⚠ 没有可发布的 plugin（检查 marketplace.json 中的 version 字段）")
            return 0
        else:
            print(f"❌ 未知 marketplace 操作: {args.mp_command}", file=sys.stderr)
            return 1
    except RuntimeError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


def _handle_project(args):
    if not args.project_command:
        print("❌ 请指定 project 操作: init, add-target, remove-target, list, info, delete", file=sys.stderr)
        return 1
    try:
        if args.project_command == "init":
            targets = [t.strip() for t in args.targets.split(",") if t.strip()]
            if not targets:
                print("❌ --targets 不能为空", file=sys.stderr)
                return 1
            entry = proj.create_project(args.name, targets)
            print(f"✅ 项目已创建: {entry['name']} ({entry['id'][:8]}...)")
            print(f"   目标数: {len(entry['targets'])}")
            for t in entry['targets']:
                print(f"     - {t}")
            return 0
        elif args.project_command == "add-target":
            pid, entry = proj.get_project_by_name(args.project_id)
            if not entry:
                pid = args.project_id
                entry = proj.get_project(pid)
            if not entry:
                print(f"❌ 项目未找到: {args.project_id}", file=sys.stderr)
                return 1
            updated = proj.add_target(pid, args.path)
            print(f"✅ 已添加目标到 {updated['name']}: {args.path}")
            return 0
        elif args.project_command == "remove-target":
            pid, entry = proj.get_project_by_name(args.project_id)
            if not entry:
                pid = args.project_id
                entry = proj.get_project(pid)
            if not entry:
                print(f"❌ 项目未找到: {args.project_id}", file=sys.stderr)
                return 1
            updated = proj.remove_target(pid, args.path)
            print(f"✅ 已从 {updated['name']} 移除目标: {args.path}")
            return 0
        elif args.project_command == "list":
            projects = proj.list_projects()
            if not projects:
                print("(没有项目)\n💡 使用 'skillreg project init --name <名称> --targets <路径,...>' 创建")
                return 0
            for entry in projects:
                print(f"{entry['name']}  ({entry['id'][:8]}...)")
                for t in entry.get('targets', []):
                    print(f"  - {t}")
            return 0
        elif args.project_command == "info":
            pid, entry = proj.get_project_by_name(args.project_id)
            if not entry:
                pid = args.project_id
                entry = proj.get_project(pid)
            if not entry:
                print(f"❌ 项目未找到: {args.project_id}", file=sys.stderr)
                return 1
            print(f"名称: {entry['name']}")
            print(f"ID:   {entry['id']}")
            print(f"创建: {entry.get('created_at', 'unknown')}")
            print(f"目标目录 ({len(entry.get('targets', []))}):")
            for t in entry.get('targets', []):
                import os
                exists = "✅" if os.path.isdir(t) else "❌"
                print(f"  {exists} {t}")
            return 0
        elif args.project_command == "delete":
            pid, entry = proj.get_project_by_name(args.project_id)
            if not entry:
                pid = args.project_id
            proj.delete_project(pid)
            name = entry['name'] if entry else args.project_id
            print(f"✅ 项目已删除: {name}")
            return 0
        else:
            print(f"❌ 未知 project 操作: {args.project_command}", file=sys.stderr)
            return 1
    except ValueError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
