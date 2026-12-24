# Changelog

All notable changes to this project are written here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.0.2] - 2026-12-24

### Security

- **`make mutation` runs only in a sandbox.** This concerns only people who
  run `make mutation` in a clone; using the guard, the launcher and the
  installer was never affected. That command runs the tests against the code
  with one step changed at a time, and in 2.0.1 nothing kept a changed step
  from deleting or overwriting files outside the tests. No such change is
  known in this project; in another one, Verbatim, a run deleted everything
  its user had in `/tmp`. The run now sees a read-only file system, a private
  `/tmp` and home folder and no network, and can change only a copy of the
  clone. It needs Linux with bubblewrap. Without a sandbox, on macOS included,
  it refuses to start and says why.

## [2.0.1] - 2026-12-24

### Fixed

- **`(( ... ))` is read the way bash reads it.** A command substitution
  inside an arithmetic command, `(( n = $(rm -rf /srv/data; echo 1) ))`, is
  now inspected. After `if`, `while`, `then` or `{`, a shift such as
  `(( flags & 1 << 4 ))` was read as the start of a heredoc, and that hid
  every line after it from the guard. `((cd /srv && rm -rf data); (echo
  done))`, which bash runs as two subshells, was skipped as arithmetic, with
  or without a `$` in front.
- **A pipeline that goes on to the next line is one pipeline.** With the
  `|` at the end of a line, `curl ... |` and `sh` below it were read as two
  commands, so the download was not seen to reach the shell.
- **A heredoc with no command in front of it is read.** `<<EOF` on a line of
  its own still expands the `$(...)` in its body, and the guard now looks
  there.
- **`env -` is seen through**, as `env -i` already was:
  `env - rm -rf /srv/data` is held.
- **`bash +x` reads its standard input**, as `bash -x` does, so
  `curl ... | bash +x` is held.
- **The reason for `~+`, `~-` and `~2` is right.** `rm -rf ~+/build` was held
  with the words "another user's home directory". Those are directories the
  shell remembers, and the reason now says so.

### Added

- **More of the guard is pinned down.** The command table grows from 633 to
  770 rows, and `tests/test-guard.sh` now also checks what `check`
  prints for a person, the colours it uses on a terminal, the wording of
  every reason the guard gives, commands that stop in the middle of a quote
  or a heredoc, and that a string a shell parses again is followed eight
  levels down and no further. `bash tests/test-guard.sh
  protocol` runs everything but the table.
- **Mutation testing of the command guard.** `make mutation` changes the
  hook one small step at a time and counts the changes the suites catch.
  [docs/mutation-testing.md](docs/mutation-testing.md) has the result and
  the reason for every change that is left, and a weekly workflow fails if
  the score falls. The fixes above came out of it.
- **[CONTRIBUTING.md](CONTRIBUTING.md)**: what is welcome, how to set up,
  where a change starts and what it needs before it is merged.

## [2.0.0] - 2026-12-24

The hook is a new program with a new name and a new default, so an existing
install has to be redone: run `python3 install.py` in the project. It
replaces the 1.x entry in `settings.json` and tells you the old file can go.

### Changed

- **The hook now asks instead of warning.** 1.x added a warning to the
  agent's context and let the command run. Claude Code delivers that context
  beside the command's result, so the warning arrived after the fact. The
  hook now answers `ask` by default, which brings back Claude Code's
  permission prompt with the reasons. `warn` keeps the old behaviour and
  `deny` refuses outright; the mode is the last word of the hook's entry in
  `settings.json`.
- **The hook reads commands with a parser instead of seven regular
  expressions.** It is now `.claude/hooks/command-guard.py` (was
  `advisory-guard.sh`). It understands quoting, `;` `&&` `||` and pipes,
  subshells, substitutions, heredocs, redirects, wrappers such as `sudo`,
  `env` and `xargs`, and strings a shell parses again (`bash -c`, `eval`,
  `ssh`). A commit message that mentions `rm -rf` is no longer flagged, and
  `sudo bash -c 'rm -rf "$DIR"'` no longer slips through.
- **Rules know where the project is.** A recursive delete inside the project
  passes; one outside it, of the whole project, or of a path held in a
  variable is held. The same goes for `chmod -R` and `chown -R`.
- `settings.json` uses the exec form of a command hook (`command` and
  `args`), which needs Claude Code 2.1.139 or later, and carries the
  published `$schema`.
- The launcher is POSIX `sh` (was bash). It no longer carries a list of
  subcommands that goes out of date: a first argument of one lowercase word
  is left alone. It also stands aside for `--bg`, `--cloud`, `--desktop`,
  `--restricted`, `--allow-dangerously-skip-permissions`, `--help`,
  `--version`, bundled short flags such as `-cp`, and when run as root.
- `claude-sessions` prefers a title you set yourself, lists only real session
  transcripts, and rejects a malformed `-n`.
- `templates/CLAUDE.md` moved to `.claude/rules/delegation.md`, which Claude
  Code loads without any edit to your own `CLAUDE.md`.
- The README is rebuilt around real terminal output. Its one image is a
  straight capture made by `make shots`; the earlier rendered images are gone.

### Added

- Two rules: `discard-changes` (`git reset --hard`, `git clean -f`,
  `git stash drop`, `git checkout .`, `git restore .`) and `system-write`
  (a redirect, `tee` or `dd` onto a system file or a shell startup file).
  `find -delete`, `git push --mirror` and `+refspec`, `wipefs`, `blkdiscard`,
  `chown -R` and downloads piped to an interpreter joined the existing rules.
- `command-guard.py check COMMAND` says what the guard makes of a command,
  and `command-guard.py rules` lists the rules.
- `install.py`: installs into a project or for the user, merges into an
  existing `settings.json`, and uninstalls exactly what it installed.
- `tests/guard-table.txt`, a table of 633 commands that the guard must hold,
  must leave alone, or is known to miss, and property tests over it.
- Tests for the session lister and the installer, `make verify`, a CI run on
  Python 3.9, `SECURITY.md`, this changelog and `.editorconfig`.

### Removed

- `.claude/hooks/advisory-guard.sh` and `templates/CLAUDE.md` (see above).
- `scripts/readme-visuals.py` and the image sources under `docs/readme/src`
  that it used.

## [1.0.1] - 2026-11-09

### Changed

- The launcher leaves `claude purge` alone (Claude Code 2.1.319).
- CI uses `actions/checkout` v7.
- Python bytecode is ignored by git.

## [1.0.0] - 2026-11-08

### Added

- The `reviewer` and `verifier` subagents.
- `advisory-guard.sh`, a `PreToolUse` hook that warns on seven patterns of
  risky shell command.
- `bin/claude`, a launcher that skips permission prompts only in interactive
  terminal sessions, and `bin/claude-sessions`.
- `templates/CLAUDE.md`, delegation and verification rules.

[2.0.2]: https://github.com/gallowforge/agent-guardrails/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/gallowforge/agent-guardrails/compare/v2.0.0...v2.0.1
[2.0.0]: https://github.com/gallowforge/agent-guardrails/compare/v1.0.1...v2.0.0
[1.0.1]: https://github.com/gallowforge/agent-guardrails/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/gallowforge/agent-guardrails/releases/tag/v1.0.0
