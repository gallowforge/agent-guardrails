# Contributing

agent-guardrails is a few plain files for Claude Code: a hook that reads every shell command before it runs and holds it when one of eight rules matches, two subagents that review work they did not write, and two optional commands.

## What is welcome, and what is not

Welcome:

- **A command the guard gets wrong**: a risky one it lets through, or a harmless one it holds. The most useful form is the row for [tests/guard-table.txt](tests/guard-table.txt), with or without the fix. A gap with no fix yet is still worth a `miss` row, because the table is the list of known gaps.
- **Shell syntax the parser misreads.** It reads POSIX `sh` and `bash`.
- **A shell the launcher fails under.** `LAUNCHER_SHELLS="sh bash dash busybox" bash tests/test-launcher.sh` runs every case under the shells you name.
- **An installer case**: a `settings.json` it does not merge cleanly, a file an uninstall leaves behind or should not have removed.
- **Proof on a platform the README lists as not proven**, macOS first: the output of `make verify` there.
- **A statement in the README that is not true.**

Not taken:

- **A dependency.** The hook, the installer and `claude-sessions` are Python 3.9, standard library only, and the launcher is POSIX `sh`. Nothing is downloaded or built on install, and that stays.
- **A hook that does more than read and print.** It reads its input and prints at most one line. It does not run a command, open a file or a connection, or follow a script to see what it does. [SECURITY.md](SECURITY.md) counts anything else as a security bug.
- **Wording that sells the guard as a sandbox.** It is a second look, and the README's Limits section says what it cannot see.
- **Other agent clients, and Windows shells.** The files use Claude Code's formats, and the hook reads Bash commands.
- **An installer that edits a shell startup file**, or writes outside the folders its help text names.
- **A number or a terminal session in the README that the tools did not print.** `tests/test-readme.py` runs every guard session shown there again and checks every count.

## What you need

- Python 3.9 or later as `python3`. CI runs 3.9 and the runner's own `python3`; 3.14 is what the suites run on here.
- `bash` (5.3 here), a POSIX `sh`, GNU `make` (4.4 here) and `git`.
- [ShellCheck](https://www.shellcheck.net) for `make lint` (0.11 here).

Claude Code itself is not needed: the suites give the hook its input directly, and the launcher is tested against a stub.

Two targets need more, and neither is part of `make verify`: `make shots` needs Chrome or Chromium and ImageMagick, and `make mutation` needs Linux with bubblewrap and downloads one Python package into the clone the first time it runs.

## Your first change

```sh
git clone https://github.com/gallowforge/agent-guardrails
cd agent-guardrails
make verify
```

`make verify` is everything CI runs. It ends with `verify: all checks passed`, and it uses no network and no root.

Ask the guard about a command:

```console
$ python3 .claude/hooks/command-guard.py check 'rm -rf ~/'
HOLD  1 rule matched: recursive-delete

  rm -rf ~/
    recursive-delete: recursively deletes ~, outside the project
```

A change to what the guard holds starts in the table. Add a row to [tests/guard-table.txt](tests/guard-table.txt) under the heading it belongs to. The file's first lines explain the three verdicts:

```
flag  recursive-delete  rm -rf /srv/data
pass  -  rm -rf node_modules
miss  -  RM="rm -rf"; $RM /srv/data
```

Then run the suite that reads it, see the new row fail, change `.claude/hooks/command-guard.py`, and run it again:

```sh
bash tests/test-guard.sh
python3 tests/test-guard-properties.py
```

The second suite puts every `flag` row inside 17 wrappers and every other row in 6 harmless settings, so a new row has to hold there as well.

A new row changes the counts the README quotes. `make verify` names each one that no longer matches, with the number to write.

## Where things are

| Path | What it is |
| --- | --- |
| `.claude/hooks/command-guard.py` | The hook, one file in five numbered parts: reading the command the way a shell would, where a path lands, seeing through wrappers, the rules, and the answer for Claude Code and for a person. |
| `.claude/agents/`, `.claude/rules/` | The reviewer and verifier subagents, and the rule that tells a session when to use them. |
| `.claude/settings.json` | The hook's entry, as the installer writes it. |
| `install.py` | The installer and uninstaller. |
| `bin/claude`, `bin/claude-sessions` | The launcher (POSIX `sh`) and the session lister. |
| `tests/` | The suites below, and `guard-table.txt`. |
| `docs/readme/` | The README images, `src/shots.py` that makes them from real runs, and `IDENTITY.md` on how the README should look. |
| `docs/mutation-testing.md` | What mutation testing found in the hook, and what is left. |

## The tests

| Suite | Command | What it covers |
| --- | --- | --- |
| Command guard | `bash tests/test-guard.sh` | Every row of the table through the real hook as a `PreToolUse` payload, then the hook protocol, the command line, what `check` prints, and the wording of every reason. `bash tests/test-guard.sh protocol` runs everything but the table. |
| Properties | `python3 tests/test-guard-properties.py` | The table's rows inside wrappers, and generated shell text that must not crash the parser. |
| Launcher | `bash tests/test-launcher.sh` | When `bin/claude` adds its flag, under each shell, with a stub `claude` and Python's `pty`. |
| Session lister | `bash tests/test-sessions.sh` | `bin/claude-sessions` against transcript folders it builds. |
| Installer | `bash tests/test-install.sh` | `install.py` and its uninstall, with `HOME` set to a temporary folder. |
| README | `make verify` | Runs the five suites, then `tests/test-readme.py` holds the README to their output. |
| Lint | `make lint` | Shell and Python syntax, `settings.json`, ShellCheck. |

`make test` runs the five suites. Add `-v` to a suite to list every passing case. None needs root, a container or a network, and each writes only under a temporary folder it removes.

### Mutation testing

```sh
make mutation
```

changes the hook one small step at a time, in copies under `.mutation/`, and counts the changes the suites catch. It is not part of `make verify`. [docs/mutation-testing.md](docs/mutation-testing.md) has the score and the reason for every change that is not caught. `make mutation MUTATION_WORKERS=2` uses two processes instead of four, and `make mutation MUTATION_FLAGS=--resume` carries on a run that was stopped. Run it after a change to the hook's logic: a new survivor in `.mutation/tree/.mutation/report.txt` is a line of the hook no row and no check depends on.

**A changed step can delete files.** The run executes code that nobody has read, with your rights. So it happens in a sandbox, [scripts/mutation-sandbox.sh](scripts/mutation-sandbox.sh): the file system is read-only, `/tmp` and every home folder are private and empty, there is no network, and the one folder it can change is a copy of the clone in `.mutation/tree/`. That needs Linux with bubblewrap installed. Where there is no sandbox, macOS included, `make mutation` refuses to start; run the `mutation` workflow in your fork instead. Do not run Cosmic Ray without the sandbox.

## What CI runs

[ci.yml](.github/workflows/ci.yml) runs `make verify` on every push and pull request, twice: on `ubuntu-latest` with its own `python3`, and on `ubuntu-24.04` with Python 3.9. [mutation.yml](.github/workflows/mutation.yml) runs `make mutation` once a week and on request, shared among six machines, and fails if the score falls under the floor in the `Makefile`.

## Before a change is merged

- **A test that fails without it.** For the guard that is a row in the table, or a check in the later parts of `tests/test-guard.sh` for the hook protocol, the command line and the wording. For the launcher, the session lister and the installer it is a case in their suite.
- **`make verify` passes**, which includes the README's counts and sessions.
- **The docs say what the code does**: the README where behaviour a user sees changes, and its Limits section when a known gap opens or closes.
- **A line in [CHANGELOG.md](CHANGELOG.md)** under `## [Unreleased]`, in the Keep a Changelog groups the file uses. Leave the version alone: the hook, the README and the changelog are checked against each other.

## Bugs and security

Open an issue for a bug. Say which version you have (`python3 .claude/hooks/command-guard.py --version`), and for the guard give the exact command and what `check` prints for it.

A command that gets past the guard is a gap in a rule and belongs in an ordinary issue or a pull request. For anything that puts users at risk, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Licence

[MIT](LICENSE). Contributions are accepted under the same licence.
