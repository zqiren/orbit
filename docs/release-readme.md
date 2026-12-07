# Orbit

[English](#orbit-english)

在 Claude Code 或 Codex 里第一句输入"继续"，就接着另一个智能体里的会话做下去，不用重新解释。

目前只支持 Apple 芯片的 Mac。

## 安装

1. 复制下面整段，粘贴给 Claude Code 或 Codex：

```
{{PROMPT_ZH}}
```

2. 装好后，在装了 Orbit 的智能体里自己做一步：
   - Claude Code：输入 `/reload-plugins`，或开一个新会话。
   - Codex：下次打开时出现 "Hooks need review"，选 "Trust all and continue"。

## 卸载

1. 打开过"会话互通"的话，先在 Orbit 图标的右键菜单里关掉它。
2. 在终端运行：

```
~/.local/bin/orbit quit
claude plugin uninstall orbit@orbit-local
claude plugin marketplace remove orbit-local
codex plugin remove orbit@orbit-local
codex plugin marketplace remove orbit-local
rm -rf ~/.local/bin/orbit ~/.local/share/orbit ~/.orbital-plugin ~/Library/LaunchAgents/dev.orbit.launcher.plist
```

3. 没有用 Orbital 应用的话，再删 `~/Library/Application Support/Orbital`。
4. 项目里的 `orbital/` 文件夹是这个项目的记忆，留着或自己删。

Orbit 来自 [Orbital](https://orbital.top)，许可证 GPL-3.0-or-later。

---

# Orbit (English)

Type "continue" as your first message in Claude Code or Codex to pick up the session you had in another agent, with no re-explaining.

For now, Apple-silicon Macs only.

## Install

1. Copy all of this and paste it into Claude Code or Codex:

```
{{PROMPT_EN}}
```

2. Once it is set up, do one step yourself in each agent Orbit went into:
   - Claude Code: type `/reload-plugins`, or open a new session.
   - Codex: the next time it opens it shows "Hooks need review"; pick "Trust all and continue".

## Remove

1. If you turned on "Cross-Agent Sessions", turn it off first in the Orbit mark's right-click menu.
2. Run in a terminal:

```
~/.local/bin/orbit quit
claude plugin uninstall orbit@orbit-local
claude plugin marketplace remove orbit-local
codex plugin remove orbit@orbit-local
codex plugin marketplace remove orbit-local
rm -rf ~/.local/bin/orbit ~/.local/share/orbit ~/.orbital-plugin ~/Library/LaunchAgents/dev.orbit.launcher.plist
```

3. If you do not use the Orbital app, also delete `~/Library/Application Support/Orbital`.
4. The `orbital/` folder in a project is that project's memory: keep it or delete it yourself.

Orbit is from [Orbital](https://orbital.top). License: GPL-3.0-or-later.
