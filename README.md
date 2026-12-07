# Orbit

[English](#orbit-english)

在 Claude Code 或 Codex 里第一句输入"继续"，就接着另一个智能体里的会话做下去，不用重新解释。

目前只支持 Apple 芯片的 Mac。

## 安装

1. 复制下面整段，粘贴给 Claude Code 或 Codex：

```
帮我装上 Orbit：装好以后，我在装了 Orbit 的智能体里第一句输入"继续"，就能接着另一个智能体里的会话做下去。

1. 在终端运行下面这一条命令。它会写到当前文件夹以外（~/.local、你自己的设置、Orbit 的文件）；如果沙箱拦下，请我批准后在沙箱外运行。
   curl -fsSL https://github.com/zqiren/orbit/releases/latest/download/install.sh | sh && ~/.local/bin/orbit first-run "<你的名字>"
   <你的名字>：你自己这个智能体的名字，照你平时的叫法写（比如 Claude Code、Codex、MiniMax Code）。
2. 照它打印的内容做：
   - 用一句话告诉我装好了什么；如果它说 Orbit 装不进你这个智能体，也照实告诉我；
   - 如果它列出了可以装 Orbit 的智能体，问我一次要不要装上，我说要就运行它给的命令；
   - 用几句话告诉我它在我过去的会话里找到了什么；
   - 提出接着做另一个智能体最新的那个会话；我同意就运行它给的 recap 命令，用两三句话说那个会话做到哪了、下一步是什么，先不要动手；
   - 最后把"需要我自己做"的几条转告我。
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
Set up Orbit for me. Once it is set up, typing "continue" as my first message in an agent Orbit is installed in picks up the session I had in another agent.

1. Run this one command in the shell. It writes outside this folder (~/.local, your own settings, Orbit's files); if your sandbox blocks it, ask me to approve running it outside the sandbox.
   curl -fsSL https://github.com/zqiren/orbit/releases/latest/download/install.sh | sh && ~/.local/bin/orbit first-run "<your name>"
   <your name>: your own name as an agent, the way you usually call yourself (for example Claude Code, Codex, MiniMax Code).
2. Do what it prints:
   - tell me in one line what was set up; if it says Orbit cannot be installed in you, tell me that plainly too;
   - if it lists agents Orbit can be installed in, ask me once whether to add Orbit there, and if I say yes, run the command it gives;
   - tell me in a few lines what it found in my past sessions;
   - offer to continue the newest session from the other agent; if I say yes, run the recap command it gives and tell me in two or three sentences where that session stood and what the next step is, without starting the work;
   - finally, pass on the lines for me to do.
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

---

## 源代码

这个仓库里是 Orbit 的源代码和测试。

- `src/orbital_plugin/`：Orbit 本身（命令行、钩子、仪表盘的服务端）。
- `plugin/`：Claude Code、Codex 等智能体安装用的插件包，由 `tools/render_packages.py` 生成。
- `web/`：仪表盘和启动器的网页前端。
- `vendor/`：从 [Orbital 应用](https://github.com/zqiren/Orbital)原样复制过来的代码，由 `tools/sync_from_app.py` 写入，不在这里修改。
- `tests/`：Python 测试，`tests/fixtures/` 里是编造的会话数据。
- `tools/`：生成、同步、打包用的脚本。

运行测试（需要 [uv](https://docs.astral.sh/uv/)、Node.js 22.18 或更高版本和 pnpm）：

```
uv sync
uv run pytest
cd web && node --test tests/*.test.ts
```

构建发布包（只支持 Apple 芯片的 Mac）：先 `cd web && pnpm install && pnpm build`，再运行

```
uv run python tools/build_release.py --base-url <发布地址> --python <python-build-standalone 3.12 压缩包> --wheels <依赖 wheel 文件夹>
```

`uv run python tools/build_release.py --help` 列出全部选项。

许可证：GPL-3.0-or-later，见 `LICENSE`。

## Source

This repository holds Orbit's source code and tests.

- `src/orbital_plugin/`: Orbit itself (the command, the hooks, the dashboard's server).
- `plugin/`: the plugin packages Claude Code, Codex and the other agents install, written by `tools/render_packages.py`.
- `web/`: the dashboard's and the launcher's web front end.
- `vendor/`: code copied unchanged from the [Orbital app](https://github.com/zqiren/Orbital) by `tools/sync_from_app.py`; never edited here.
- `tests/`: the Python tests; `tests/fixtures/` holds invented sessions.
- `tools/`: scripts that generate, sync and build.

Run the tests (needs [uv](https://docs.astral.sh/uv/), Node.js 22.18 or later and pnpm):

```
uv sync
uv run pytest
cd web && node --test tests/*.test.ts
```

Build the release (Apple-silicon Macs only): first `cd web && pnpm install && pnpm build`, then run

```
uv run python tools/build_release.py --base-url <release address> --python <python-build-standalone 3.12 tarball> --wheels <folder of dependency wheels>
```

`uv run python tools/build_release.py --help` lists every option.

License: GPL-3.0-or-later, see `LICENSE`.
