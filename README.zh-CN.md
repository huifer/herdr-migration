# herdr-migrate

<p align="center"><img src="docs/og.png" alt="herdr-migrate — 从 Herdr TUI 迁移到桌面版，agent 对话原样续接" width="720"></p>

把 **Herdr TUI** 的会话迁移到 **Herdr 桌面版**——space、tab、pane，以及最重要的：agent 的对话。

[English](README.md) | **简体中文**

## 为什么需要这个工具

Herdr 的 TUI 和桌面版是**两个独立 runtime**：TUI 有自己的 server，桌面版的终端跑在 `herdr-core`（`hc`）里。官方没有提供导入功能——TUI 里启动的 agent 不会出现在桌面版里。

但真正值钱的东西——**agent 的对话历史——从来就不在 Herdr 手里**。每个 agent 自己把会话存在磁盘上：

- **pi** → `~/.pi/agent/sessions/<cwd-slug>/*.jsonl`
- **Claude Code** → `~/.claude/projects/<cwd-slug>/*.jsonl`

所以布局可以重建，每个 agent 都能从原对话原样续接。

## 它做什么

| Herdr TUI | 桌面版 | 实现方式 |
|---|---|---|
| workspace | space | `herdr-app do space.new --name --folder` |
| tab | tab | `herdr-app do tab.new --name --space --folder` |
| pane（额外的） | pane split | `herdr-app do pane.split --direction --pane` |
| pi agent | pi，同一会话 | `pi --session <snapshot 记录的 jsonl 路径>` |
| Claude agent | Claude，同一会话 | `claude --continue` |
| 普通 shell | 同目录 shell | （不带 argv） |

## 环境要求

- macOS 或 Linux，已安装 [Herdr](https://herdr.dev)：
  - **TUI**（`herdr`），且 server 正在运行
  - **桌面版**（`herdr-app`，自带 `herdr-core`）
- Python 3.10+

## 快速上手

```bash
# 1. 看看 TUI 里有什么（会标出哪些已经在桌面版）
python3 migrate.py --list

# 2. 预览某个项目的迁移计划——什么都不改
python3 migrate.py --only 某个项目

# 3. 没问题就真执行
python3 migrate.py --apply --only 某个项目

# 或者一次全迁
python3 migrate.py --apply
```

默认 dry-run。`--apply` 在终端里运行时会先确认（`--yes` 跳过）。

## 工作原理

1. **抓取** —— 运行 `herdr api snapshot`，结果缓存在 `~/.config/herdr-migration/tui-snapshot.json`（绝不写进仓库；也可用 `--snapshot` 指定现成文件）。
2. **重建** —— 在桌面版里依次执行 `space.new` → `tab.new` → `pane.split`，保留 tab 名、每个 pane 的工作目录和 split 方向。
3. **续接** —— 用 agent 自己的会话文件重启：
   - pi：`pi --session <snapshot 里记录的 jsonl 路径>`
   - Claude：`claude --continue`（该目录最近的会话）
4. 每个 space 的第一个 tab 通过 `space.new --tab` 创建，不会留下多余的默认空 tab。

## 参数

| 参数 | 说明 |
|---|---|
| `--list` | 列出 snapshot 里的 workspace 后退出 |
| `--only 子串` | 只处理 label 包含该子串的 workspace |
| `--exact` | `--only` 改为精确匹配（避免 `aff` 撞上 `aff JSON-LD 上线预备`） |
| `--apply` | 真正创建（默认 dry-run） |
| `--yes` | 跳过 `--apply` 的确认 |
| `--snapshot 路径` | 使用现成的 snapshot 文件 |
| `--lang en\|zh` | 输出语言（默认跟随 `$LANG`） |

## 注意事项

- **正在 `working` 的 agent**：等它 idle/done 之后再迁它所在的 workspace。
- **一个会话文件只能一头写**：迁移前先在 TUI 里退出该 agent，避免 TUI 和桌面版同时写同一个 pi 会话 jsonl。
- **同一目录有多个 Claude 会话**：`--continue` 取最近的；要指定就用 `claude --resume <id>`。
- **布局不是像素级还原**：split 比例是近似值；其余（名字、目录、方向）都会保留。
- TUI 可以继续留着当兜底。全部确认无误后再 `herdr session stop default`。

## 安全性

本工具只**读** TUI（通过 snapshot API），只在桌面版里**创建**东西。它不会停 TUI server、不会杀进程、不会改动 agent 的会话文件。

## 许可证

[MIT](LICENSE)
