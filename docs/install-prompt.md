# The install prompt

What a new user pastes into whichever agent they already use. The same prompt works in any agent: the agent passes its own name, as it calls itself, to `orbit first-run`, which matches it leniently ("Claude Code", "claude", "claude-code"), does the work and prints the facts the agent cannot find out by itself (what to install next, what it found, the newest session from another agent, and what the user must do: `/reload-plugins` in Claude Code, "Trust all and continue" in Codex). In an agent Orbit cannot be installed in, or one it does not know, it says so plainly, still imports and scans, says whether that agent's sessions are read, and lists the agents on the machine Orbit can be installed in.

Chinese is the source of truth; the English is derived from it. `{{INSTALL_URL}}` is the public address of the release, given once to the build: `tools/build_release.py --base-url https://github.com/<owner>/<repo>/releases/latest/download` writes it into `install.sh` (which downloads `orbit-macos-arm64.tar.gz` from the same address, or `ORBIT_BASE_URL`), into `prompt-zh.txt` and `prompt-en.txt` (the two blocks below, ready to paste) and into `README.md`, the page people copy the prompt from (`docs/release-readme.md`, which takes both blocks whole). The build stops if any of them keeps a `{{...}}` mark.

Measured and explained in `docs/build/day-one-install-report.md`.

## 中文（原文）

```
帮我装上 Orbit：装好以后，我在装了 Orbit 的智能体里第一句输入"继续"，就能接着另一个智能体里的会话做下去。

1. 在终端运行下面这一条命令。它会写到当前文件夹以外（~/.local、你自己的设置、Orbit 的文件）；如果沙箱拦下，请我批准后在沙箱外运行。
   curl -fsSL {{INSTALL_URL}}/install.sh | sh && ~/.local/bin/orbit first-run "<你的名字>"
   <你的名字>：你自己这个智能体的名字，照你平时的叫法写（比如 Claude Code、Codex、MiniMax Code）。
2. 照它打印的内容做：
   - 用一句话告诉我装好了什么；如果它说 Orbit 装不进你这个智能体，也照实告诉我；
   - 如果它列出了可以装 Orbit 的智能体，问我一次要不要装上，我说要就运行它给的命令；
   - 用几句话告诉我它在我过去的会话里找到了什么；
   - 提出接着做另一个智能体最新的那个会话；我同意就运行它给的 recap 命令，用两三句话说那个会话做到哪了、下一步是什么，先不要动手；
   - 最后把"需要我自己做"的几条转告我。
```

## English (derived)

```
Set up Orbit for me. Once it is set up, typing "continue" as my first message in an agent Orbit is installed in picks up the session I had in another agent.

1. Run this one command in the shell. It writes outside this folder (~/.local, your own settings, Orbit's files); if your sandbox blocks it, ask me to approve running it outside the sandbox.
   curl -fsSL {{INSTALL_URL}}/install.sh | sh && ~/.local/bin/orbit first-run "<your name>"
   <your name>: your own name as an agent, the way you usually call yourself (for example Claude Code, Codex, MiniMax Code).
2. Do what it prints:
   - tell me in one line what was set up; if it says Orbit cannot be installed in you, tell me that plainly too;
   - if it lists agents Orbit can be installed in, ask me once whether to add Orbit there, and if I say yes, run the command it gives;
   - tell me in a few lines what it found in my past sessions;
   - offer to continue the newest session from the other agent; if I say yes, run the recap command it gives and tell me in two or three sentences where that session stood and what the next step is, without starting the work;
   - finally, pass on the lines for me to do.
```

## For a local try-out

With no public host yet, the first half of the command is replaced by the installer next to the archive (it reads the archive from beside itself):

```
sh <folder with install.sh and orbit-macos-arm64.tar.gz>/install.sh && ~/.local/bin/orbit first-run "<name>"
```
