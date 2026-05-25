# skillreg-cli

Skill 注册、同步与看板管理工具 — 注册/转换/同步 skill、一键管理看板。

## 安装

```bash
# 推荐：使用 uv tool
uv tool install git+https://git.woa.com/kexjhhuang/skillreg-cli.git

# 备选：pipx
pipx install git+https://git.woa.com/kexjhhuang/skillreg-cli.git

# 更新
uv tool upgrade skillreg-cli
```

## 快速开始

```bash
# 1. 配置环境变量
export SKILLREG_AGENT_SKILLS_ROOT="/path/to/agent-skills"

# 2. 查看同步状态
skillreg sync status

# 3. 打开看板
skillreg dashboard open

# 4. 启动 daemon（注册/转换前）
skillreg server start
```

## 命令参考

### 注册与转换（需要 daemon）

| 命令 | 说明 |
|------|------|
| `skillreg server start` | 启动 daemon 服务 |
| `skillreg server stop` | 停止 daemon 服务 |
| `skillreg server status` | 查看 daemon 状态 |
| `skillreg register <path>` | 注册外部 skill 目录 |
| `skillreg register <path> --force` | 强制覆盖同名 skill |
| `skillreg convert <name>` | 转换文件 skill 为 git 子仓 |
| `skillreg list` | 列出已注册 skills |

### 同步（不需要 daemon）

| 命令 | 说明 |
|------|------|
| `skillreg sync skills` | 同步 skills 到本地 agents 目录 |
| `skillreg sync skills --dry-run` | 预演同步 |
| `skillreg sync skills --target DIR` | 同步到指定目录 |
| `skillreg sync status` | 查看同步状态 |
| `skillreg sync submodules` | 同步所有子仓库 |
| `skillreg sync submodules --dry-run` | 预演子仓库同步 |
| `skillreg sync submodules --push` | 同步后推送 |

### 看板（不需要 daemon）

| 命令 | 说明 |
|------|------|
| `skillreg dashboard start` | 后台启动看板 dev server |
| `skillreg dashboard stop` | 停止看板 |
| `skillreg dashboard open` | 启动看板并在浏览器打开（已启动则直接打开） |

### 诊断（不需要 daemon）

| 命令 | 说明 |
|------|------|
| `skillreg config` | 环境检查 |

## 环境变量

| 变量 | 说明 | 必需 |
|------|------|------|
| `SKILLREG_AGENT_SKILLS_ROOT` | agent-skills 仓库根目录 | 是 |
| `SKILLREG_DASHBOARD_URL` | 看板地址（默认 `http://localhost:5173`） | 否 |

## 开发

```bash
# 本地安装
uv tool install -e .

# 前台运行 daemon（调试用）
skillreg server start --foreground
```
