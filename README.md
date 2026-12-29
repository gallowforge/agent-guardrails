# agent-guardrails

A second look before Claude Code runs a risky shell command, and a review by an agent that did not write the work.

[![ci](https://img.shields.io/github/actions/workflow/status/gallowforge/agent-guardrails/ci.yml?branch=main&label=ci)](https://github.com/gallowforge/agent-guardrails/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/gallowforge/agent-guardrails)](https://github.com/gallowforge/agent-guardrails/releases)
[![licence](https://img.shields.io/github/license/gallowforge/agent-guardrails)](LICENSE)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.webp">
  <img src="docs/readme/hero-light.webp" alt="A terminal runs the command guard on three commands. It holds a recursive delete of a variable path inside sudo bash -c, passes a git commit whose message only mentions rm -rf, and holds a curl download piped into sh, giving the rule and the reason each time." width="840">
</picture>

[Quickstart](#quickstart) · [How it works](#how-it-works) · [How it is tested](#how-it-is-tested) · [Limits](#limits) · [Changelog](CHANGELOG.md)

A coding agent that works in your shell will sooner or later type `rm -rf "$DIR"` with `DIR` unset, force-push over a colleague's commits, or pipe a download into `sh`. And when it reports the work done, the only reader so far is the session that wrote it, looking at its own change through the assumptions that produced it.

agent-guardrails is a few plain files that Claude Code already understands. A hook reads every shell command before it runs, the way a shell would, and when one of eight rules matches it brings back the permission prompt with the reason. Two subagents, a reviewer and a verifier, check the work and the facts in a context of their own. There is no service and nothing to keep running: one Python file, three Markdown files, and an installer that can take them out again.

## It reads the command, not the string

A pattern match on `rm -rf` stops a commit message and misses `sudo bash -c`. The guard splits a command into words the way a shell does, looks through wrappers and quoted commands, and knows where your project is: deleting `node_modules` inside it is everyday work, deleting outside it is held.

```console
$ python3 .claude/hooks/command-guard.py check 'rm -rf ~/.ssh && chmod -R 777 /srv'
HOLD  3 rules matched: recursive-delete, permissions, credentials

  rm -rf ~/.ssh
    credentials: names a credential file (~/.ssh)
    recursive-delete: recursively deletes ~/.ssh, outside the project

  chmod -R 777 /srv
    permissions: makes /srv writable by every user on the machine
$ python3 .claude/hooks/command-guard.py check 'rm -rf node_modules dist'
PASS  no rule matched
$ python3 .claude/hooks/command-guard.py check 'git push --force-with-lease origin main'
PASS  no rule matched
$ python3 .claude/hooks/command-guard.py check 'ssh deploy@203.0.113.7 "sudo rm -rf /var/www/$RELEASE"'
HOLD  1 rule matched: recursive-delete

  sudo rm -rf /var/www/$RELEASE
    recursive-delete: recursively deletes a path that comes from a variable
    or a command's output, which the guard cannot check
$ python3 .claude/hooks/command-guard.py check 'grep -rn "rm -rf" scripts/'
PASS  no rule matched
```

`check` is the same code the hook runs, with the answer written for a person. It exits 1 on a hold and 0 on a pass.

## Eight rules, each with a reason

```console
$ python3 .claude/hooks/command-guard.py rules
recursive-delete  rm -r, find -delete: outside the project, all of it, or a variable
discard-changes   git reset --hard, clean -f, stash drop, checkout . and restore .
force-push        git push --force, -f, --mirror or +refspec; --force-with-lease passes
remote-code       a curl or wget download fed straight to a shell or an interpreter
permissions       chmod to world-writable; chmod, chown or chgrp -R outside the project
credentials       a command or redirect that names an SSH, GPG or cloud credential file
raw-disk          mkfs, wipefs, blkdiscard, or a write to a block device
system-write      a redirect, tee or dd onto a system file or a shell startup file
```

Every rule is written out as rows of [tests/guard-table.txt](tests/guard-table.txt): the commands it must hold, the near misses it must leave alone, and the commands it is known not to catch.

## You decide what a match does

Claude Code sends each Bash command to the hook as JSON before it runs. For a command that matches, the hook answers with one line of JSON, shown here through a pretty-printer. For anything else it prints nothing.

```console
$ printf '%s' '{"tool_name":"Bash","cwd":"/work/project","tool_input":{"command":"git push -f origin main"}}' | python3 .claude/hooks/command-guard.py ask | python3 -m json.tool
{
    "hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "ask",
        "permissionDecisionReason": "agent-guardrails wants a second look at this command (force-push).\n- force-push: `git push -f origin main` overwrites history on the remote; --force-with-lease refuses when the remote has moved.",
        "additionalContext": "agent-guardrails held this command for the user's approval because it matched risk rules (force-push).\n- force-push: `git push -f origin main` overwrites history on the remote; --force-with-lease refuses when the remote has moved."
    }
}
```

The last word of the hook's entry in `settings.json` is its mode. `install.py --mode` sets it.

| Mode | What Claude Code does with a match |
| --- | --- |
| `ask` (the default) | Shows its permission prompt with the reasons. You approve or refuse. In a `claude -p` run, where nobody can answer, the command is refused and the agent reads the reasons. |
| `deny` | Does not run the command. The agent reads the reasons and has to find a narrower way, or leave the command to you. |
| `warn` | Runs the command. The reasons reach the agent beside the command's result, which is too late to stop it. This is what 1.x did. |

## A reviewer and a verifier that did not write the work

`reviewer` reads a finished diff in a fresh context and reports only what is wrong, with `file:line` for each finding. `verifier` checks specific claims (a flag, an API's behaviour, a number) against primary sources and returns a verdict for each: correct, partially correct, false, or could not verify. Both are ordinary subagent files in `.claude/agents/`. Claude Code picks them by their descriptions, `.claude/rules/delegation.md` tells the main session when to hand work to them, and you can ask by name: "use the reviewer agent on this change".

## Two optional commands

`claude-sessions` lists the saved sessions of the directory you are in, newest first, each with the exact command that reopens it. It reads the transcripts on every run, so the list cannot go stale. This is its output for an invented project:

```console
$ claude-sessions
LAST USED    SIZE  TITLE                                                       RESUME WITH
  12m ago    413K  Paginate the orders API                                     claude --resume 3f2a9c1e-7b4d-4e8a-9c21-5d6f7a8b9c01
   3h ago    969K  checkout: flaky test, root cause                            claude --resume a81c5e02-19f3-4b7d-8e44-0c2b6d9e1f37
   1d ago    233K  why does the api container restart every night              claude --resume c47d0b9a-52e6-4f18-b3a7-9e1d2c3f4a56
   4d ago   1541K  Move webhooks to a queue                                    claude --resume e905f3b7-6a2c-4d91-a5e8-7b3c1d0f2e49
   9d ago     88K  Add rate limiting to the public API                         claude --resume 17b6d4c8-0e5a-4c23-9f70-a4b8e2d6c315
$ claude-sessions -n 2 api
LAST USED    SIZE  TITLE                                                       RESUME WITH
  12m ago    413K  Paginate the orders API                                     claude --resume 3f2a9c1e-7b4d-4e8a-9c21-5d6f7a8b9c01
   1d ago    233K  why does the api container restart every night              claude --resume c47d0b9a-52e6-4f18-b3a7-9e1d2c3f4a56
```

The launcher is a `claude` command that sits ahead of the real one on `PATH`. Read this before you install it.

With the launcher on `PATH`, every `claude` you start at a terminal runs with `--dangerously-skip-permissions`. That flag puts the session in `bypassPermissions` mode. In that mode Claude Code does not ask before it:

- creates, edits or overwrites a file, including files in `.git` and `.claude`
- runs a shell command
- fetches a URL or calls a tool of a connected server

Everything runs at once, with your user's full rights: your files, your SSH keys, your cloud credentials, your network. That covers a mistake by the agent, and it covers instructions hidden in a web page or a file the agent reads. What still asks or refuses is short: deny and ask rules in your own settings, Claude Code's built-in check on a few removals such as `rm -rf /` and `rm -rf ~`, and the answer of a hook. The command guard is such a hook, for its eight rules and for nothing else. Claude Code's documentation says to use this mode only in isolated environments such as containers and virtual machines.

Install the launcher only on a machine, and use it only in folders, where you accept that risk. If you do not, leave it out; nothing else in this repository needs it.

The launcher leaves the flag out, and Claude Code behaves as if the launcher were not there, when stdin or stdout is not a terminal (scripts, pipes, cron, CI), in print mode, for background, cloud and desktop sessions, for every subcommand (`claude mcp`, `claude update`) and for a one-word prompt, which looks like one, when you pass a permission flag yourself, and when you are root. For one session with prompts, run `claude --permission-mode default`.

## Quickstart

You need Claude Code 2.1.139 or later and Python 3.9 or later as `python3`. Nothing is downloaded or built.

```sh
git clone https://github.com/gallowforge/agent-guardrails
cd your-project
python3 ../agent-guardrails/install.py
```

```console
$ python3 ../agent-guardrails/install.py
agent-guardrails 2.0.2: installing into .claude
  added     .claude/hooks/command-guard.py
  added     .claude/agents/reviewer.md
  added     .claude/agents/verifier.md
  added     .claude/rules/delegation.md
  added     .claude/settings.json (PreToolUse hook on Bash, mode ask)

Claude Code loads the hook in new sessions, and in a running one when it
sees settings.json change. To see what the guard makes of a command:
    python3 .claude/hooks/command-guard.py check 'rm -rf ~/'
```

An existing `settings.json` keeps everything it has; one hook entry is added to it. Commit the `.claude` folder and everyone who works on the project gets the same guard. In an interactive session Claude Code runs hooks only after you have accepted its trust dialog for the folder.

Every other way to run it, from the same folder:

| To | Run |
| --- | --- |
| install for every project of yours | `python3 ../agent-guardrails/install.py --user` |
| refuse instead of ask | `python3 ../agent-guardrails/install.py --mode deny` |
| install only some parts | `python3 ../agent-guardrails/install.py hook` (the parts are `hook`, `agents` and `rules`) |
| add `claude-sessions` to `~/.local/bin` | `python3 ../agent-guardrails/install.py sessions` |
| add the launcher | `python3 ../agent-guardrails/install.py launcher`, then put the folder it names on `PATH` |
| take out what an install added | the same command with `--uninstall` |

The installer records every file it writes, with a checksum, in `.claude/agent-guardrails.json`. An uninstall removes exactly those files, takes its one entry back out of `settings.json`, and leaves any file you have edited since. It never edits a shell startup file.

To install by hand, copy `.claude/agents`, `.claude/hooks` and `.claude/rules` into your project's `.claude` folder and merge the `hooks` block of [.claude/settings.json](.claude/settings.json) into yours.

## How it works

| Question | Answer |
| --- | --- |
| How does the hook see a command? | Claude Code runs it for every `PreToolUse` event of the `Bash` tool and writes the event as JSON to its stdin. The hook reads `tool_input.command` and `cwd`, which it takes as the project folder. |
| How is a command read? | By a small parser: quotes and escapes, `;` `&&` `\|\|` `\|` and newlines, subshells and groups, `$(...)` and backticks, heredocs and here-strings, redirects, `if`, `for`, `while` and `case`. |
| What does it look through? | Wrappers that run another command (`sudo`, `env`, `xargs`, `timeout`, `nice`, `nohup`, `busybox` and others), `find -exec`, and strings a shell parses again: `bash -c`, `eval`, `su -c`, an `ssh` command line, a heredoc or `echo` fed to a shell. It follows `cd`. |
| How does it place a path? | It resolves `~`, `$HOME`, `$PWD` and relative paths, then asks where the path is: inside the project, the project itself, its `.git`, `/tmp`, or outside. A path held in any other variable cannot be placed, and that is itself a reason to hold a recursive delete. |
| What if the hook fails? | Input that is not a hook event, or another tool's event, exits 0 with no output. A command it cannot read exits 0 with a note for you. If `python3` is missing or the hook runs past its 10 second timeout, Claude Code carries on as if there were no hook; add `"onFailure": "block"` to the entry (Claude Code 2.1.295 or later) to refuse instead. |
| Does it run anything? | No. It reads its input and prints at most one line. It opens no file and no connection. |
| How does the launcher decide? | Both of stdin and stdout must be terminals, no argument may choose print mode or a permission setting, and the first argument must not be a single lowercase word, which is how every subcommand looks. It finds the real `claude` by walking `PATH` past its own folder. |
| Where do sessions come from? | `$CLAUDE_CONFIG_DIR/projects/<path>/<session id>.jsonl`, with `~/.claude` as the default. The title is the name you gave the session, else Claude Code's own title, else the first thing you typed. |

## How it is tested

One command runs everything CI runs:

```console
$ make verify
lint: shell and Python syntax, settings.json, ShellCheck on 7 files: clean
table: 770 rows (462 flag, 257 pass, 51 known misses)
guard: 907 passed, 0 failed
properties: 9704 passed, 0 failed
launcher: 70 passed, 0 failed (shells: sh bash; sh is bash)
sessions: 20 passed, 0 failed
install: 75 passed, 0 failed
readme: every number and every guard session in README.md matches
verify: all checks passed
```

| Suite | Count | Command |
| --- | --- | --- |
| Command guard: the table and the hook protocol | 907 | `bash tests/test-guard.sh` |
| Command guard: properties | 9,704 | `python3 tests/test-guard-properties.py` |
| Launcher | 70 | `bash tests/test-launcher.sh` |
| Session lister | 20 | `bash tests/test-sessions.sh` |
| Installer and uninstaller | 75 | `bash tests/test-install.sh` |
| README | this section and every guard session above | `python3 tests/test-readme.py` (run by `make verify`) |
| ShellCheck | 7 shell files, default severity, no findings | `make lint` |

- **The table.** [tests/guard-table.txt](tests/guard-table.txt) has 770 commands: 462 the guard must hold for exactly the rules named, 257 it must leave alone, and 51 risky ones it is known to miss. Each row goes to the real hook as a `PreToolUse` payload. A miss row fails on the day the guard starts catching it, so the list of gaps cannot drift from the code. The other 137 checks of the suite cover the JSON the hook returns in each mode, input that is not a hook event, the command line, what `check` prints for a person, and the wording of every reason the guard gives.
- **Properties.** Every held command must stay held inside 17 wrappers (after `sudo`, in a subshell, in `bash -c`, in a heredoc fed to `bash`, on an `ssh` command line and so on), and every passing command must stay silent in 6 harmless settings. 5,000 generated strings of shell syntax and every prefix of every table command must be read without an exception.
- **Launcher.** 35 cases, each under `sh` and `bash`, with a stub `claude` that prints the arguments it received, with and without a pseudo-terminal. On CI `sh` is dash. `LAUNCHER_SHELLS="sh bash dash busybox" bash tests/test-launcher.sh` adds other shells you have.
- **Installer.** Every case runs with `HOME` set to a temporary folder: an empty project, a project with its own settings, hooks and agents, user scope, `CLAUDE_CONFIG_DIR`, a symlinked `settings.json`, files that are not ours, and invalid JSON. After an uninstall the tree is compared with the one before the install, byte for byte.
- **Mutation testing.** `make mutation` changes the hook one small step at a time and counts the changes the suites catch: 3,483 of 3,800. [docs/mutation-testing.md](docs/mutation-testing.md) gives the reason for each of the others. It runs on request, apart from `make verify`.
- **CI** runs `make verify` twice on every push and pull request: on `ubuntu-latest` with its own `python3`, and on `ubuntu-24.04` with Python 3.9.

## Limits

The command guard is a warning and a second look. It is not a sandbox, and it does not make an agent safe to leave alone with things you cannot afford to lose.

- **It reads text.** It does not run the command, so it cannot know what a variable holds, what a script, a `make` target or an `npm` script does once started, or what `python3 -c`, `node -e` or `perl -e` code does. `RM="rm -rf"; $RM /srv/data`, `./cleanup.sh` and `python3 -c "import shutil; shutil.rmtree('/srv/data')"` all pass. So do `docker exec` and `kubectl exec` command lines, aliases, and a download saved to a file and run in a second step.
- **It sees only the Bash tool.** The agent can also change files with its Edit and Write tools, call MCP tools, and run PowerShell on Windows. None of those reach this hook. An agent that is refused a command can write the same command into a script and run the script.
- **Eight rules are eight rules.** A plain `rm` of one file, `git checkout -- src/`, `git branch -D`, `truncate`, `sudo cp` over a file in `/etc`, and `cat .env` are not held. The 51 known gaps are the `miss` rows of the table.
- **It holds some harmless commands.** `D=build; rm -rf "$D"` is held because the guard does not follow assignments, and `grep -rn id_rsa docs/` because it names a credential file. In `ask` mode that costs one keypress.
- **What is proven is the hook's side.** The tests prove what the hook prints for a given command. What Claude Code then does with `ask`, `deny` and `additionalContext` is taken from its documentation and command line at version 2.1.356, and was not reproduced in a live session here. The documentation states that a hook's `deny` holds in every permission mode, `--dangerously-skip-permissions` included; if you use that mode and want the firmest setting, install with `--mode deny`.
- **Shell syntax.** The parser reads POSIX `sh` and `bash`. It does not read `fish` or PowerShell, and `zsh`-only syntax is skimmed.

Platforms:

| | Supported | Proven by |
| --- | --- | --- |
| Agent client | Claude Code 2.1.139 or later. No other client: the files use Claude Code's formats. | Checked against the documentation and `claude --help` of 2.1.356. |
| Linux | Yes. | CI on x86-64, Ubuntu 26.04 and 24.04. Nothing in the kit depends on the architecture; arm64 was not run. |
| macOS | Expected to work: POSIX `sh` and Python only. | Not proven. Nothing was run on macOS. |
| Windows | No. The launcher is a shell script and the hook reads Bash commands only. WSL counts as Linux. | Not run. |
| Python | 3.9 or later, standard library only. | CI on 3.9 and on the runner's own `python3`. |
| Launcher's shell | Any POSIX `sh`. | dash and bash on CI; BusyBox ash by hand. |

## Security, changelog, licence

This project is shared as it is. It takes no issues or pull requests, and there is no support. The licence is MIT, so you are free to copy it and change it. [CONTRIBUTING.md](CONTRIBUTING.md) says how to work on your own copy, and [SECURITY.md](SECURITY.md) what the hook can and cannot do. Changes are in [CHANGELOG.md](CHANGELOG.md). The licence is [MIT](LICENSE).

Made by [Ali Husain](https://gallowforge.dev).
