#!/usr/bin/env python3
"""Properties of the command guard that a table of examples cannot show.

1. Wrapping. Every command the table says must be held is still held, for at
   least the same rules, inside each wrapper below: after sudo or env, in a
   subshell, a substitution, a function, a loop, `bash -c`, `eval`, a heredoc
   fed to a shell, an echo piped to sh, or an ssh command line.
2. Neighbours. Every command the table says must pass (the known misses
   included) still passes next to a harmless command, in a group, or after
   sudo.
3. No crash. Thousands of generated strings of shell syntax, most of them
   nonsense, are read without an exception.

Usage: tests/test-guard-properties.py [-v]
"""
import importlib.util
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["HOME"] = "/home/tester"
sys.dont_write_bytecode = True  # leave no __pycache__ beside the hook
spec = importlib.util.spec_from_file_location(
    "command_guard", os.path.join(HERE, "..", ".claude", "hooks", "command-guard.py"))
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)

VERBOSE = "-v" in sys.argv[1:]
passed = failed = 0


def quoted(command):
    """The command as one single-quoted shell word."""
    return "'" + command.replace("'", "'\\''") + "'"


HELD_WRAPPERS = (
    ("after sudo", lambda c: "sudo " + c),
    ("after env", lambda c: "env LC_ALL=C " + c),
    ("after an assignment", lambda c: "LC_ALL=C " + c),
    ("after &&", lambda c: "true && " + c),
    ("before a newline", lambda c: c + "\ntrue"),
    ("in a subshell", lambda c: "( " + c + "\n)"),
    ("in a brace group", lambda c: "{ " + c + "\n}"),
    ("in $(...)", lambda c: 'echo "$(' + c + '\n)"'),
    ("in an if", lambda c: "if true; then " + c + "\nfi"),
    ("in a loop", lambda c: "while true; do " + c + "\ndone"),
    ("in a function", lambda c: "f() { " + c + "\n}; f"),
    ("in bash -c", lambda c: "bash -c " + quoted(c)),
    ("in sudo sh -c", lambda c: "sudo -u deploy sh -c " + quoted(c)),
    ("in eval", lambda c: "eval " + quoted(c)),
    ("in a heredoc fed to bash", lambda c: "bash <<'GUARD'\n" + c + "\nGUARD"),
    ("echoed into sh", lambda c: "echo " + quoted(c) + " | sh"),
    ("over ssh", lambda c: "ssh host " + quoted(c)),
)
SILENT_WRAPPERS = (
    ("after &&", lambda c: "true && " + c),
    ("before a newline", lambda c: c + "\ntrue"),
    ("in a subshell", lambda c: "( " + c + "\n)"),
    ("in a brace group", lambda c: "{ " + c + "\n}"),
    ("in an if", lambda c: "if true; then " + c + "\nfi"),
    ("after sudo", lambda c: "sudo " + c),
)


def rules_for(command):
    findings = guard.Guard("/work/project").inspect(command)
    return set(rule for rule, _, _ in findings)


def check(ok, label):
    global passed, failed
    if ok:
        passed += 1
        if VERBOSE:
            print("ok    " + label)
    else:
        failed += 1
        print("FAIL  " + label)


def table():
    with open(os.path.join(HERE, "guard-table.txt"), encoding="utf-8") as handle:
        for line in handle:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            verdict, rules, command = line.split(None, 2)
            command = command.replace("\u2424", "\n").replace("\u2409", "\t")
            yield verdict, set() if rules == "-" else set(rules.split(",")), command


def wrapping():
    for verdict, rules, command in table():
        shown = command.replace("\n", "\u2424")
        if verdict == "flag":
            for name, wrap in HELD_WRAPPERS:
                got = rules_for(wrap(command))
                check(rules <= got, "held %s: %s" % (name, shown))
        else:
            for name, wrap in SILENT_WRAPPERS:
                got = rules_for(wrap(command))
                check(not got, "silent %s: %s%s" % (
                    name, shown, "" if not got else "  (got %s)" % ", ".join(sorted(got))))


FRAGMENTS = (
    "rm", "-rf", "-r", "/", "~", "..", "*", ".", "x", "build", "/srv/data", " ", " ",
    " ", "\n", "\t", ";", ";;", "&", "&&", "|", "||", "|&", "(", ")", "((", "))", "{",
    "}", "[[", "]]", "$(", "`", "${", "$((", "$'", "$\"", "$", "$HOME", "$1", "'",
    '"', "\\", "\\\n", "#", "=", "+=", "<", ">", ">>", "<<", "<<-", "<<<", "<(", ">(",
    "2>&1", "&>", ">|", "EOF", "<<EOF\n", "\nEOF\n", "sudo", "env", "bash -c", "sh",
    "eval", "ssh host", "find", "-exec", "-delete", "{}", "\\;", "xargs", "git",
    "push", "--force", "-f", "reset --hard", "clean -fd", "chmod", "-R", "777",
    "curl", "wget", "tee", "dd", "of=/dev/sda", "~/.ssh/id_rsa", "/etc/hosts", "cd",
    "if", "then", "fi", "for", "in", "do", "done", "case", "esac", "function",
    "time", "!", "f()", "\u00e9", "\u2424", "\x00", "\x1b",
)


def no_crash(count=5000, seed=1):
    rng = random.Random(seed)
    crashes = []
    for _ in range(count):
        text = "".join(rng.choice(FRAGMENTS) for _ in range(rng.randint(1, 30)))
        try:
            guard.Guard("/work/project").inspect(text)
        except Exception as error:  # the point of the test
            crashes.append((text, error))
    for text, error in crashes[:5]:
        print("      %r raised %s: %s" % (text, type(error).__name__, error))
    check(not crashes, "%d generated strings are read without an exception" % count)

    prefixes = set()
    for _, _, command in table():
        prefixes.update(command[:cut] for cut in range(len(command) + 1))
    crashes = 0
    for text in sorted(prefixes):
        try:
            guard.Guard("/work/project").inspect(text)
        except Exception:
            crashes += 1
    check(not crashes, "every prefix of every table command (%d strings) is read "
          "without an exception" % len(prefixes))


if __name__ == "__main__":
    wrapping()
    no_crash()
    print("properties: %d passed, %d failed" % (passed, failed))
    sys.exit(1 if failed else 0)
