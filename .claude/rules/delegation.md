# Delegation and verification

These rules go with the `reviewer` and `verifier` agents and the
`command-guard.py` hook. They tell the main session when to hand work to a
context that did not produce it.

## Delegate by default

- File discovery, codebase and dependency mapping, "where is X": hand to the
  built-in `Explore` agent. Summaries come back, not raw file dumps. Keep the
  main context for decisions and synthesis.
- A specific, falsifiable claim (the current behaviour of a library or API, a
  changelog fact, the exact syntax of a tool): hand to the `verifier` agent
  instead of asserting it from memory. This is not optional for anything
  time-sensitive or version-specific. Training data goes stale, and secondhand
  summaries repeat each other's mistakes. For Claude Code's own features, use
  the built-in `claude-code-guide` agent.
- Review before calling something done: hand to the `reviewer` agent, which
  runs in a fresh context that did not write the code. Do not self-review as
  the last check on anything nontrivial.
- Units of work that are truly independent: run them in parallel across
  subagents. Do not parallelise work that shares state just to look fast.

## Verification discipline

A confident summary of documentation is a common source of invented features,
wrong flag names and paths that do not exist. A summarising pass can add an
error while correcting another one. Check primary sources (official docs,
`--help`, source, changelog), not other summaries, before stating anything as
fact.

## Stored notes go stale: check the machine, not the note

Memory files and notes written by earlier or parallel sessions contradict each
other in practice. Before acting on a stored note about the state of a system,
check it against the live system, and prefer a functional test to a status
line: a service can log an alarming error at every start and still work, and a
round trip through it is the real answer. When a note turns out to be wrong,
correct it in the same session.

## Effort and model

Lower the effort or the model for mechanical, low-stakes subagent work (for
example `Explore` fanning out over many files) instead of running every
delegated task at the highest cost.

## The command guard

A `PreToolUse` hook, `command-guard.py`, reads every Bash command before it
runs. When a command matches one of its rules it is held for the person at
the keyboard to approve (the default), refused, or only noted, depending on
the mode the hook was installed in. The reason reaches you either way.

- A held command is not an error and not something to route around. Do not
  retry it in a different spelling, hide it in a variable or a script, or
  split it up so the guard no longer recognises it.
- Prefer the narrower command: name the exact paths instead of a variable or
  a glob, stay inside the project, use `git push --force-with-lease` instead
  of `--force`, and download a script to a file and read it before running it.
- If the wide command is what the task needs, say why in plain words and let
  the person decide.
