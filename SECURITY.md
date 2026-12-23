# Security policy

## Supported versions

The latest release gets fixes. Older releases do not.

## Reporting a problem

Write to ali@gallowforge.dev, or use "Report a vulnerability" on the
repository's Security tab. Please do not open a public issue for something
that puts users at risk. Say which version you have
(`python3 .claude/hooks/command-guard.py --version`), your operating system
and Claude Code version, and the exact command or input that shows the
problem. You will get an answer, and credit in the changelog if you want it.

## What counts

These are security bugs, and reports of them are welcome:

- The hook runs, writes or sends anything. It is meant to read its input and
  print one line of JSON, nothing else.
- Input that makes the hook hang, or exit in a way that stops a session.
- The installer writes outside the folders its help text names, replaces a
  file that is not its own without `--force`, or an uninstall removes a file
  it did not install.
- The launcher adds `--dangerously-skip-permissions` when nobody is at the
  terminal: in a script, a pipe, a cron job, CI, or print mode.
- `claude-sessions` writes anything, or reads outside the transcript
  directory it names.

## What does not

The command guard is a second look, not a sandbox. It reads the text of a
command and cannot see what a variable holds, what a script does once it
runs, or what another tool does. A command that gets past it is a gap in a
rule, not a breach, and the known gaps are listed as `miss` rows in
[tests/guard-table.txt](tests/guard-table.txt) and under Limits in the
README. A new one is worth an ordinary issue or a pull request that adds the
row.
