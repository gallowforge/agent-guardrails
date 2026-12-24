# Mutation testing

Mutation testing changes the code one small step at a time (a `<` becomes `<=`, a `1` becomes a `2`, an `and` becomes an `or`) and runs the tests against each changed copy, which is called a mutant. A mutant that makes a test fail is caught; one that passes every test shows something the tests do not check.

This page says what is changed, how to run it, what the score is, and why each mutant that is left was left alone.

## What is run

```sh
make mutation
```

The tool is [Cosmic Ray](https://github.com/sixty-north/cosmic-ray) 8.9.0. The first run installs it into a virtualenv under `.mutation/`, which is the only time anything here downloads a package. [`tests/mutation.py`](../tests/mutation.py) hands the mutants to its workers, prints the table below, and writes `.mutation/report.txt`, which the sandbox leaves in `.mutation/tree/`, with the change behind every mutant that was not caught. The working tree is never changed: each worker edits its own copy of the hook.

A full run takes about twenty minutes on a desktop machine, with four processes. `make mutation MUTATION_WORKERS=2` uses fewer, and `make mutation MUTATION_FLAGS=--resume` carries on a run that was stopped.

**What keeps a mutant in bounds.** A mutant is code that nobody has read, running with your rights: a step that deletes a folder of its own can become one that deletes `/tmp`. [`scripts/mutation-sandbox.sh`](../scripts/mutation-sandbox.sh) runs Cosmic Ray in a bubblewrap sandbox. The file system is read-only there, except for `.mutation/tree/`, a copy of the clone that stands in the clone's place. `/tmp`, `/var/tmp`, `/run` and every home folder are private and start empty. There is no network, no process but its own, and none of your environment variables but `PATH` and `TERM`. Without such a sandbox, on macOS included, `make mutation` refuses to start. On GitHub it runs directly, because the machine is thrown away afterwards. [`scripts/mutation-sandbox-test.sh`](../scripts/mutation-sandbox-test.sh) plants a step that deletes `/tmp`, the home folder, the folder above the clone and the clone, and checks that all four survive.

**What is changed.** All of `.claude/hooks/command-guard.py`: the parser, the paths, the wrappers, the rules, and the answer it prints. That file makes every decision this project makes.

**What is not.** Cosmic Ray changes operators, comparisons, numbers, `True` and `False`, `not`, `and` and `or`, `break` and `continue`, decorators and exception types, and it makes loops run no times. It does not change strings or regular expressions, so a misspelled command name in a rule would not show up here; the table is what catches that. The installer, the launcher and the session lister have suites of their own and are not mutated.

**Which tests run.** A mutant has to get past three suites, the cheapest first:

1. Every row of [`tests/guard-table.txt`](../tests/guard-table.txt), through the hook's own entry point. `tests/test-guard.sh` starts one Python process per row; this does the same in a single process, with a fresh hook for each row.
2. `tests/test-guard-properties.py`.
3. `tests/test-guard.sh protocol`, which is that suite without the table.

The launcher, session lister, installer and README suites do not load the hook's logic and are left out. A suite may run three times as long as it takes on the unchanged hook, plus five seconds. After that the mutant is stopped and counts as caught, which is right for an endless loop. `--confirm` also runs the whole of `tests/test-guard.sh` against each mutant that is left.

## The result

The score is mutants caught, stopped ones included, over mutants generated.

| | Generated | Killed | Timed out | Survived | Score |
| --- | ---: | ---: | ---: | ---: | ---: |
| First run, 633 rows in the table | 3,700 | 2,512 | 177 | 1,011 | 72.7% |
| Now, 770 rows | 3,800 | 3,333 | 150 | 317 | 91.7% |

By part of the hook, now:

| Part | Generated | Killed | Timed out | Survived | Score |
| --- | ---: | ---: | ---: | ---: | ---: |
| The rule list and the limits | 2 | 2 | 0 | 0 | 100.0% |
| 1. Reading the command the way a shell would | 1,595 | 1,325 | 138 | 132 | 91.7% |
| 2. Where a path lands | 411 | 398 | 0 | 13 | 96.8% |
| 3. Seeing through wrappers | 278 | 184 | 2 | 92 | 66.9% |
| 4. The rules | 1,167 | 1,082 | 10 | 75 | 93.6% |
| 5. Talking to Claude Code and to people | 347 | 342 | 0 | 5 | 98.6% |

Part 3 is low because of one piece of code that nothing uses, the first group below. Without it that part is at 90.7%.

**What the first run found.** The table held the rules to their verdicts, but only the ordinary spellings of them. Rarely used options, the edges of the parser and the exact words of a reason had no row and no check. 137 rows and 104 checks of the protocol and the wording close that.

Working through the survivors also turned up five ways past the guard, which are fixed: `(( ... ))` read as a subshell, so that a `<<` in it swallowed the lines after it, a pipeline that goes on after a line break, a here-document with no command in front of it, `env -`, and `bash +x`. Each has its rows in the table and its line in the [changelog](../CHANGELOG.md).

## The 317 that are left

Each one was read. They fall into seven groups.

| Group | Mutants | Why the tests cannot tell them apart |
| --- | ---: | --- |
| Option values nobody asks for | 73 | `operands()` can skip the value that follows an option such as `-t DIR`. No rule passes it a list of such options, so that branch never changes the answer |
| A separator read twice | 42 | `&&`, `\|\|`, `;;` and `;&` are skipped as one separator. Skipping one character too few leaves a second separator, which is read as an empty command, and an empty command does nothing |
| Work another line does as well | 18 | `${` inside `${` has a branch of its own and the general one reads it the same way. Assignments after `sudo` and `env` are dropped once there and again when the command behind them is read. The rest of a variable's name is read as plain letters, and the word comes out the same |
| A comparison that is never on the other side | 84 | `<` for `<=` or `!=` where the index only ever goes up by one and stops at the end, `>=` for `==` on the largest value there is, `<=` for `==` on a name when every other name that reaches the line sorts after it. Some would differ on input that does nothing, such as `git restore --hard`, which git refuses |
| A slice or a start position with the same thing in it | 79 | A search that starts one character early on a character it would skip anyway, a slice that takes in the command's own name where only options are looked for, a slice cut one longer before a test on its first letter |
| Any negative number | 6 | "Not found" is `-1`, and only its sign is read |
| A value or a branch that is never used | 15 | The safety net for a character no branch consumed, which every character has a branch for, a default every caller overrides, the second half of an answer whose first half is already "unknown" |

The first group is code the hook could do without, and so is the loop behind 40 of the 42 in the second. It is harmless, so it stays until that part of the hook is changed for another reason.

## The weekly run

[`.github/workflows/mutation.yml`](../.github/workflows/mutation.yml) runs `make mutation` every Monday and when it is started by hand. It shares the mutants among six machines (`--part 1/6` and so on), puts the outcomes together (`--merge`), and keeps the report as an artifact. It is not part of CI on a push. It fails when the score is under 90%, the floor set as `MUTATION_MIN` in the [`Makefile`](../Makefile): a little under today's score, so a change to the hook without rows for it shows up within a week.

A new survivor is either a missing row or one more line for the table above. Write the row, or say why not.
