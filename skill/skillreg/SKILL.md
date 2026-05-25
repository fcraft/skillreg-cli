---
name: skillreg
description: "Skill 注册、同步与看板管理工具。当 agent 需要注册/转换/同步 skill 或管理看板时使用。触发场景：(1) 用户说'注册这个skill'、(2) 用户说'把这个skill转为子仓'、(3) 用户说'同步skills'或'同步子仓库'、(4) 用户说'启动看板'或'打开看板'、(5) 用户提到 skillreg、skill-register、skill-convert、skill-sync、skill-dashboard。"
---

# skillreg — Skill 注册、同步与看板管理

注册/转换/同步 skill、一键管理看板。

## Setup

```bash
export SKILLREG_AGENT_SKILLS_ROOT="/path/to/agent-skills"
```

安装 CLI（首次使用前）：

```bash
uv tool install git+https://git.woa.com/kexjhhuang/skillreg-cli.git
```

## Usage

### 注册与转换（需要 daemon）

```bash
skillreg server start                          # 启动 daemon
skillreg register /path/to/my-skill            # 注册外部 skill
skillreg register /path/to/my-skill --force    # 强制覆盖同名 skill
skillreg convert my-skill-name                 # 转换文件 skill 为 git 子仓
skillreg list                                  # 列出已注册 skills
```

### 同步（不需要 daemon）

```bash
skillreg sync skills --dry-run                 # 预演 skill 同步
skillreg sync skills --target /path/to/agents  # 同步到指定目标
skillreg sync status                           # 查看同步状态
skillreg sync submodules --dry-run             # 预演子仓库同步
skillreg sync submodules --push                # 同步子仓库并推送
```

### 看板（不需要 daemon）

```bash
skillreg dashboard start                       # 后台启动看板
skillreg dashboard stop                        # 停止看板
skillreg dashboard open                        # 启动看板并在浏览器打开（已启动则直接打开）
```

### 服务管理

```bash
skillreg server start            # 启动 daemon
skillreg server status           # 查看 daemon 状态
skillreg server stop             # 停止 daemon
```

### 诊断

```bash
skillreg config                  # 环境检查
```

## 工作流程

### 场景：同步 skills

1. `skillreg sync status` 查看当前同步状态
2. `skillreg sync skills --dry-run` 预演变更
3. `skillreg sync skills` 执行同步

### 场景：打开看板

1. `skillreg dashboard open` 一键启动并打开浏览器（自动处理启动等待）

### 场景：用户说"把这个 skill 注册到 agent-skills"

1. 确保 daemon 运行：`skillreg server start`
2. 执行注册：`skillreg register <path>`
3. 验证结果

## 注意事项

- **环境变量**：`SKILLREG_AGENT_SKILLS_ROOT` 指向 agent-skills 仓库根目录
- **daemon 仅 register/convert/list 需要**：sync/dashboard/config 直接执行
- **skill 命名规范**：只允许 `[A-Za-z0-9][A-Za-z0-9_-]*`
- **convert 后的推送**：转换后需手动在 git.woa.com 建仓、添加 remote 并推送
- **dashboard open**：如未启动则自动在后台启动，等待就绪后打开系统浏览器。URL 可通过 `SKILLREG_DASHBOARD_URL` 自定义（默认 `http://localhost:5173`）
