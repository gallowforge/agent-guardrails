# Security policy

## Support

This project is shared as it is, with no support and no promise of a reply or a fix. If you find a flaw, stop using the part it affects, or fix it in your own copy: the licence allows that.

## What counts

These would be security bugs:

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
README.
