# Changelog

All notable changes to this project are written here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions
follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[2.0.0]: https://github.com/gallowforge/agent-guardrails/compare/v1.0.1...v2.0.0
[1.0.1]: https://github.com/gallowforge/agent-guardrails/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/gallowforge/agent-guardrails/releases/tag/v1.0.0
