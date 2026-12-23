#!/usr/bin/env python3
"""Hold README.md to what the test suites and the command guard really print.

    python3 tests/test-readme.py LOG

LOG is the output of `make test`. `make verify` writes it and runs this.

1. Every count in "How it is tested" equals the count the suites printed.
2. Every `console` block that runs the command guard is run again, here, and
   must print exactly what the README shows.
3. The version in CHANGELOG.md, in the hook and in the README is the same.
"""
import os
import re
import subprocess
import sys

KIT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
GUARD = "python3 .claude/hooks/command-guard.py "
problems = []


def read(*parts):
    with open(os.path.join(KIT, *parts), encoding="utf-8") as handle:
        return handle.read()


def expect(what, wanted, got):
    if wanted != got:
        problems.append("%s\n    README:  %s\n    reality: %s" % (what, got, wanted))


def counts(log):
    """The numbers the suites printed, by name."""
    found = {}
    table = re.search(r"^table: (\d+) rows \((\d+) flag, (\d+) pass, (\d+) known misses\)", log, re.M)
    if not table:
        sys.exit("test-readme: no table line in the log; did the suites run?")
    found["rows"], found["flag"], found["pass"], found["miss"] = map(int, table.groups())
    for suite in ("guard", "properties", "launcher", "sessions", "install"):
        line = re.search(r"^%s: (\d+) passed, 0 failed(.*)$" % suite, log, re.M)
        if not line:
            sys.exit("test-readme: the %s suite did not pass in the log" % suite)
        found[suite] = int(line.group(1))
        if suite == "launcher":
            found["shells"] = len(re.search(r"shells: ([^;)]*)", line.group(2)).group(1).split())
    return found


def number(text):
    return int(text.replace(",", ""))


def check_counts(readme, real):
    section = readme.split("## How it is tested", 1)[1].split("\n## ", 1)[0]
    for suite, command in (("guard", "tests/test-guard.sh"),
                           ("properties", "tests/test-guard-properties.py"),
                           ("launcher", "tests/test-launcher.sh"),
                           ("sessions", "tests/test-sessions.sh"),
                           ("install", "tests/test-install.sh")):
        row = re.search(r"^\|[^|]*\| ([\d,]+) \| `[a-z0-9]+ %s` \|$" % re.escape(command),
                        section, re.M)
        expect("the %s row of the table" % suite, real[suite], row and number(row.group(1)))
    prose = re.search(r"has ([\d,]+) commands: ([\d,]+) the guard must hold.*?"
                      r"([\d,]+) it must leave alone, and ([\d,]+) risky ones", section)
    expect("the size of the command table",
           (real["rows"], real["flag"], real["pass"], real["miss"]),
           prose and tuple(number(n) for n in prose.groups()))
    other = re.search(r"The other ([\d,]+) checks of the suite", section)
    expect("the hook protocol checks", real["guard"] - real["rows"],
           other and number(other.group(1)))
    cases = re.search(r"([\d,]+) cases, each under", section)
    expect("launcher cases for each shell", real["launcher"] // real["shells"],
           cases and number(cases.group(1)))
    gaps = re.search(r"The ([\d,]+) known gaps", readme)
    expect("the known gaps under Limits", real["miss"], gaps and number(gaps.group(1)))
    shell_files = len(re.search(r"^SHELL_FILES\s*=((?:.*\\\n)*.*)$", read("Makefile"),
                                re.M).group(1).replace("\\\n", " ").split())
    linted = re.search(r"\| ShellCheck \| (\d+) shell files", section)
    expect("the ShellCheck row", shell_files, linted and int(linted.group(1)))
    # The `make verify` block quotes the suites' own lines.
    block = re.search(r"```console\n\$ make verify\n(.*?)```", section, re.S)
    for name in ("table", "guard", "properties", "sessions", "install"):
        shown = re.search(r"^%s: .*$" % name, block.group(1) if block else "", re.M)
        printed = re.search(r"^%s: .*$" % name, LOG, re.M)
        expect("the %s line of the make verify block" % name, printed.group(0),
               shown and shown.group(0))


def check_sessions(readme):
    """Run again every console block whose commands all go to the guard."""
    env = dict(os.environ, HOME="/home/alex", NO_COLOR="1")
    ran = 0
    for block in re.findall(r"```console\n(.*?)```", readme, re.S):
        turns = re.split(r"^\$ ", block, flags=re.M)[1:]
        if not turns or not all(GUARD in turn.split("\n", 1)[0] for turn in turns):
            continue
        for turn in turns:
            command, _, shown = turn.partition("\n")
            if not re.fullmatch(r"(printf '%s' '[^']*' \| )?" + re.escape(GUARD)
                                + r"(check '[^']*'|rules|ask|warn|deny)"
                                r"( \| python3 -m json\.tool)?", command):
                problems.append("a guard session this test does not know how to run:\n    "
                                + command)
                continue
            done = subprocess.run(["bash", "-c", command], cwd=KIT, env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            expect("the output of: " + command, done.stdout, shown)
            ran += 1
    if ran < 5:
        problems.append("only %d guard sessions were found in the README" % ran)


def check_version(readme):
    hook = re.search(r'^VERSION = "([^"]+)"', read(".claude", "hooks", "command-guard.py"), re.M)
    log = re.search(r"^## \[?(\d+\.\d+\.\d+)", read("CHANGELOG.md"), re.M)
    expect("the newest version in CHANGELOG.md", hook.group(1), log and log.group(1))
    shown = re.search(r"^agent-guardrails (\d+\.\d+\.\d+): installing", readme, re.M)
    expect("the version in the README's install session", hook.group(1), shown and shown.group(1))


if len(sys.argv) != 2:
    sys.exit(__doc__.strip())
with open(sys.argv[1], encoding="utf-8") as handle:
    LOG = handle.read()
README = read("README.md")
check_counts(README, counts(LOG))
check_sessions(README)
check_version(README)
if problems:
    print("readme: %d of its statements do not match\n" % len(problems))
    for problem in problems:
        print("  " + problem)
    sys.exit(1)
print("readme: every number and every guard session in README.md matches")
