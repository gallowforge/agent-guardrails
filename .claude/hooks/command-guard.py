#!/usr/bin/env python3
"""command-guard: a second look before a risky shell command runs.

A Claude Code PreToolUse hook for the Bash tool. It reads the command the
agent is about to run, splits it the way a shell would (quotes, separators,
subshells, substitutions, heredocs, wrappers such as sudo, env and xargs,
and strings handed to `bash -c`, `eval` or `ssh`), and holds it when one of
eight rules matches.

    command-guard.py [ask|warn|deny]     hook mode: PreToolUse JSON on stdin
    command-guard.py check COMMAND       say what the guard makes of COMMAND
    command-guard.py rules               list the rules
    command-guard.py --version

    ask   Claude Code shows its permission prompt with the reasons (default)
    warn  the command runs; the reasons reach the agent beside its result
    deny  the command does not run; the agent reads the reasons

It reads text. It does not run anything, follow variables, or open the
scripts a command calls, so it is a second look and not a sandbox. Python 3.9
or later, standard library only.
"""
import json
import os
import posixpath
import re
import sys
import textwrap

VERSION = "2.0.2"
RULES = (
    ("recursive-delete",
     "rm -r, find -delete: outside the project, all of it, or a variable"),
    ("discard-changes",
     "git reset --hard, clean -f, stash drop, checkout . and restore ."),
    ("force-push",
     "git push --force, -f, --mirror or +refspec; --force-with-lease passes"),
    ("remote-code",
     "a curl or wget download fed straight to a shell or an interpreter"),
    ("permissions",
     "chmod to world-writable; chmod, chown or chgrp -R outside the project"),
    ("credentials",
     "a command or redirect that names an SSH, GPG or cloud credential file"),
    ("raw-disk",
     "mkfs, wipefs, blkdiscard, or a write to a block device"),
    ("system-write",
     "a redirect, tee or dd onto a system file or a shell startup file"),
)
RULE_ORDER = [rule for rule, _ in RULES]
MODES = ("ask", "warn", "deny")
MAX_DEPTH = 8  # how many levels of `bash -c "bash -c ..."` are followed


# --------------------------------------------------------------------------
# 1. Reading the command the way a shell would
# --------------------------------------------------------------------------

class Word:
    """One shell word after quote removal.

    `mask` has one character per character of `text`: "u" for an unquoted
    literal, "q" for a quoted or escaped one, "x" for an expansion ($VAR,
    $(...), `...`, <(...)), which is kept as written because its value only
    exists at run time. `subs` holds the parsed scripts of the command and
    process substitutions found inside the word.
    """

    __slots__ = ("text", "mask", "raw", "subs")

    def __init__(self, text="", mask=None):
        self.text = text
        self.mask = "u" * len(text) if mask is None else mask
        self.raw = text
        self.subs = []

    def add(self, text, kind):
        self.text += text
        self.mask += kind * len(text)

    @property
    def dynamic(self):
        return "x" in self.mask

    @property
    def bare(self):
        """Typed without quotes or expansions, as a reserved word must be."""
        return set(self.mask) <= {"u"}


class Command:
    """A simple command: words, redirections and heredocs."""

    def __init__(self):
        self.words = []
        self.redirects = []    # (operator, Word)
        self.heredocs = []     # (body, substitution scripts)
        self.herestrings = []  # Word
        self.groups = []       # scripts of ( ... ) found inside the command
        self.subshell = None   # script, when the command is ( ... ) itself
        self.src = ""


_NAME_START = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
_NAME_CHARS = _NAME_START + "0123456789"
_REDIRECT = re.compile(r"(\d*)(&>>|&>|<<<|<<-|<<|<>|<&|>&|>>|>\||<|>)")
_ANSI_C = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f",
           "v": "\v", "e": "\x1b", "E": "\x1b", "\\": "\\", "'": "'", '"': '"'}


class Parser:
    """A lenient reader of POSIX shell and common bash syntax.

    It never raises: text a shell would reject is still split into words on
    a best effort, because the hook must not fail on odd input.
    """

    def __init__(self, src):
        self.s = src
        self.n = len(src)
        self.i = 0
        self.pending = []  # heredocs whose bodies start after the next newline
        self.cases = [0]   # open `case` statements, per nesting level

    # -- lists, pipelines, commands ----------------------------------------

    def script(self, closer=""):
        """Read commands up to the end of input or the closing parenthesis.

        Returns a list of pipelines; a pipeline is a list of Command.
        """
        script, pipeline, sep = [], [], None
        self.cases.append(0)
        while True:
            cmd, sep = self.command(closer, after_pipe=sep == "|")
            if cmd is not None:
                pipeline.append(cmd)
            if sep == "|":
                continue
            if pipeline:
                script.append(pipeline)
                pipeline = []
            if sep is None:
                self.cases.pop()
                return script

    def command(self, closer, after_pipe=False):
        cmd = Command()
        start = self.i
        s = self.s

        def case_change():
            # +1 when this command opens a `case`, -1 when it is `esac`.
            for word in cmd.words:
                if word.bare and word.text in ("case", "esac"):
                    return 1 if word.text == "case" else -1
                if not (word.bare and word.text in PREFIX_KEYWORDS):
                    break
            return 0

        def done(sep, skip):
            cmd.src = s[start:self.i]
            self.i = min(self.i + skip, self.n)
            self.cases[-1] = max(0, self.cases[-1] + case_change())
            return (cmd if self.has_content(cmd) else None), sep

        while True:
            self.blanks()
            if self.i >= self.n:
                return done(None, 0)
            c = s[self.i]
            two = s[self.i:self.i + 2]
            if c == "\n" and after_pipe and not self.has_content(cmd):
                self.i += 1  # `a |` goes on with the next line
                self.heredoc_bodies()
                start = self.i
                continue
            if c == "\n":
                result = done(";", 1)
                self.heredoc_bodies()
                return result
            if c == "#":
                end = s.find("\n", self.i)
                self.i = self.n if end < 0 else end
                continue
            if c == ")":
                # Inside `case`, a closing parenthesis ends a pattern.
                in_case = self.cases[-1] + case_change() > 0
                return done(None if closer == ")" and not in_case else ";", 1)
            if c == ";":
                skip = 1
                while s[self.i + skip:self.i + skip + 1] in (";", "&") and skip < 3:
                    skip += 1  # ;; ;& ;;& end a case branch
                return done(";", skip)
            if c == "&" and two != "&>":
                return done(";", 2 if two == "&&" else 1)
            if c == "|":
                if two == "||":
                    return done(";", 2)
                return done("|", 2 if two == "|&" else 1)
            if c == "(":
                self.parenthesis(cmd)
                continue
            if two in ("<(", ">("):
                cmd.words.append(self.word())
                continue
            if _REDIRECT.match(s, self.i) and (c in "<>&" or not cmd.words
                                               or s[self.i - 1] in " \t"):
                self.redirect(cmd)
                continue
            before = self.i
            cmd.words.append(self.word())
            if self.i == before:  # a character no branch consumed
                self.i += 1

    def has_content(self, cmd):
        # A heredoc is content before its body has been read: `<<EOF` alone
        # on a line still expands the $(...) inside it.
        return bool(cmd.words or cmd.redirects or cmd.heredocs or cmd.groups
                    or cmd.herestrings or cmd.subshell is not None
                    or any(owner is cmd for owner, _, _, _ in self.pending))

    def parenthesis(self, cmd):
        """An opening parenthesis: subshell, arithmetic, function or array."""
        s = self.s
        if s[self.i:self.i + 2] == "((":
            end = self.arithmetic_end(self.i + 1)
            if end >= 0:  # (( arithmetic )): only its substitutions run
                cmd.groups.extend(Parser(s[self.i + 2:end - 2]).substitutions())
                self.i = end
                return
        if not cmd.words:
            self.i += 1
            cmd.subshell = self.script(")")
            return
        if s[self.i + 1:self.i + 2] == ")":  # name() starts a function body
            self.i += 2
            cmd.words.clear()
            return
        last = cmd.words[-1]
        self.i += 1
        body = self.script(")")
        if last.raw.endswith("="):  # array literal: only its substitutions run
            for pipeline in body:
                for inner in pipeline:
                    for word in inner.words:
                        last.subs.extend(word.subs)
        else:
            cmd.groups.append(body)

    def blanks(self):
        s = self.s
        while self.i < self.n:
            if s[self.i] in " \t":
                self.i += 1
            elif s[self.i:self.i + 2] == "\\\n":
                self.i += 2
            else:
                return

    # -- redirections and heredocs -----------------------------------------

    def redirect(self, cmd):
        match = _REDIRECT.match(self.s, self.i)
        op = match.group(2)
        self.i = match.end()
        self.blanks()
        if self.i >= self.n or self.s[self.i] in "\n;&|)":
            return
        target = self.word()
        if op in ("<<", "<<-"):
            quoted = "q" in target.mask or target.raw != target.text
            self.pending.append((cmd, target.text, op == "<<-", quoted))
        elif op == "<<<":
            cmd.herestrings.append(target)
        elif op in ("<&", ">&") and re.fullmatch(r"\d+-?|-", target.text):
            pass  # file descriptor duplication, not a file
        else:
            cmd.redirects.append((op, target))

    def heredoc_bodies(self):
        s = self.s
        for cmd, delimiter, strip_tabs, quoted in self.pending:
            lines = []
            while self.i < self.n:
                end = s.find("\n", self.i)
                end = self.n if end < 0 else end
                line = s[self.i:end]
                self.i = min(end + 1, self.n)
                if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                    break
                lines.append(line)
            body = "\n".join(lines)
            # An unquoted delimiter leaves $(...) and `...` in the body live.
            subs = [] if quoted else Parser(body).substitutions()
            cmd.heredocs.append((body, subs))
        self.pending = []

    def substitutions(self):
        """The command substitutions in text read as a double-quoted string."""
        word = Word()
        while self.i < self.n:
            c = self.s[self.i]
            if c == "\\":
                self.i += 2
            elif c == "$":
                self.dollar(word, True)
            elif c == "`":
                self.backtick(word)
            else:
                self.i += 1
        return word.subs

    # -- words ---------------------------------------------------------------

    def word(self):
        s = self.s
        word = Word()
        start = self.i
        while self.i < self.n:
            c = s[self.i]
            if c in "<>" and s[self.i + 1:self.i + 2] == "(":
                begin = self.i  # process substitution
                self.i += 2
                word.subs.append(self.script(")"))
                word.add(s[begin:self.i], "x")
            elif c in " \t\n;&|()<>":
                break
            elif c == "\\":
                escaped = s[self.i + 1:self.i + 2]
                self.i += 2
                if escaped != "\n":
                    word.add(escaped or "\\", "q")
            elif c == "'":
                end = s.find("'", self.i + 1)
                end = self.n if end < 0 else end
                word.add(s[self.i + 1:end], "q")
                self.i = end + 1
            elif c == '"':
                self.i += 1
                self.double_quoted(word)
            elif c == "$":
                self.dollar(word, False)
            elif c == "`":
                self.backtick(word)
            else:
                word.add(c, "u")
                self.i += 1
        self.i = min(self.i, self.n)
        word.raw = s[start:self.i]
        return word

    def double_quoted(self, word):
        s = self.s
        while self.i < self.n:
            c = s[self.i]
            if c == '"':
                self.i += 1
                return
            if c == "\\" and s[self.i + 1:self.i + 2] in ("$", "`", '"', "\\", "\n"):
                if s[self.i + 1] != "\n":
                    word.add(s[self.i + 1], "q")
                self.i += 2
            elif c == "$":
                self.dollar(word, True)
            elif c == "`":
                self.backtick(word)
            else:
                word.add(c, "q")
                self.i += 1

    def dollar(self, word, quoted):
        s = self.s
        start = self.i
        after = s[start + 1:start + 2]
        if after == "(":
            end = self.arithmetic_end(start + 2) if s[start + 2:start + 3] == "(" else -1
            if end >= 0:  # $(( arithmetic ))
                word.subs.extend(Parser(s[start + 3:end - 2]).substitutions())
                self.i = end
            else:  # $( command substitution )
                self.i = start + 2
                word.subs.append(self.script(")"))
            word.add(s[start:self.i], "x")
        elif after == "{":
            self.i = start + 2
            self.parameter(word)
            word.add(s[start:self.i], "x")
        elif after == "'" and not quoted:
            self.i = start + 2
            self.ansi_c(word)
        elif after == '"' and not quoted:
            self.i = start + 2
            self.double_quoted(word)
        elif after and (after in _NAME_START or after in "0123456789@*#?$!-"):
            end = start + 2
            if after in _NAME_START:
                while end < self.n and s[end] in _NAME_CHARS:
                    end += 1
            self.i = end
            word.add(s[start:end], "x")
        else:
            word.add("$", "q" if quoted else "u")
            self.i = start + 1

    def arithmetic_end(self, pos):
        """Index just past the `))` closing the `((` that ends at pos, or -1.

        As bash decides it: the text is arithmetic when the parenthesis that
        closes the second one is followed at once by another.
        """
        s, depth = self.s, 0
        while pos < self.n:
            if s[pos] == "(":
                depth += 1
            elif s[pos] == ")":
                depth -= 1
                if depth == 0:
                    return pos + 2 if s[pos + 1:pos + 2] == ")" else -1
            pos += 1
        return -1

    def parameter(self, word):
        """Skip ${...}, keeping any command substitution inside it."""
        s, depth = self.s, 1
        while self.i < self.n and depth:
            c = s[self.i]
            if c == "\\":
                self.i += 2
            elif c == "'":
                end = s.find("'", self.i + 1)
                self.i = self.n if end < 0 else end + 1
            elif s[self.i:self.i + 2] == "${":
                depth += 1
                self.i += 2
            elif c in "$`":
                inner = Word()  # text is re-added whole by the caller
                self.dollar(inner, True) if c == "$" else self.backtick(inner)
                word.subs.extend(inner.subs)
            else:
                depth -= c == "}"
                self.i += 1

    def ansi_c(self, word):
        """$'...' with backslash escapes decoded."""
        s, out = self.s, []
        while self.i < self.n and s[self.i] != "'":
            c = s[self.i]
            if c != "\\":
                out.append(c)
                self.i += 1
                continue
            rest = s[self.i + 1:self.i + 10]
            match = re.match(r"x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})"
                             r"|U([0-9a-fA-F]{1,8})|([0-7]{1,3})", rest)
            if match:
                digits = match.group(match.lastindex)
                code = int(digits, 8 if match.lastindex == 4 else 16)
                out.append(chr(code) if code < 0x110000 else "")
                self.i += 1 + match.end()
            else:
                out.append(_ANSI_C.get(rest[:1], "\\" + rest[:1]))
                self.i += 2
        self.i += 1
        word.add("".join(out), "q")

    def backtick(self, word):
        s = self.s
        start = self.i
        pos, body = start + 1, []
        while pos < self.n and s[pos] != "`":
            if s[pos] == "\\" and s[pos + 1:pos + 2] in ("`", "\\", "$"):
                body.append(s[pos + 1])
                pos += 2
            else:
                body.append(s[pos])
                pos += 1
        self.i = min(pos + 1, self.n)
        word.subs.append(Parser("".join(body)).script())
        word.add(s[start:self.i], "x")


# --------------------------------------------------------------------------
# 2. Where a path lands
# --------------------------------------------------------------------------

SCRATCH = ("/tmp", "/var/tmp", "/private/tmp")
_ALL_GLOB = set("*?.[]!^{},")


class Scope:
    """The directory facts for one shell context.

    `root` is the project directory (the session's working directory) and
    `pwd` the directory relative paths resolve against; `cd` moves it, and
    it is None once a `cd` cannot be followed.
    """

    def __init__(self, root, home, pwd, remote=False):
        self.root = root      # None when there is no project to stay inside
        self.home = home
        self.pwd = pwd
        self.remote = remote  # the command runs on another host, over ssh

    def copy(self):
        return Scope(self.root, self.home, self.pwd, self.remote)

    def resolve(self, word):
        """(absolute path, covers whole directory) or (None, False)."""
        text, mask = word.text, word.mask
        for name, value in (("$HOME", self.home), ("${HOME}", self.home),
                            ("$PWD", self.pwd), ("${PWD}", self.pwd)):
            rest = text[len(name):]
            if text.startswith(name) and value and (rest == "" or rest[0] == "/"):
                text, mask = value + rest, "q" * len(value) + mask[len(name):]
                break
        if "x" in mask:
            return None, False
        if text[:1] == "~" and mask[:1] == "u":
            if text != "~" and text[1] != "/":
                return None, False  # ~otheruser
            text, mask = self.home + text[1:], "q" * len(self.home) + mask[1:]
        if text[:1] != "/":
            if self.pwd is None:
                return None, False
            prefix = self.pwd.rstrip("/") + "/"
            text, mask = prefix + text, "q" * len(prefix) + mask
        stripped = text.rstrip("/") or "/"
        cut = stripped.rfind("/") + 1
        tail, tail_mask = stripped[cut:], mask[cut:len(stripped)]
        everything = (tail != "" and set(tail) <= _ALL_GLOB and "q" not in tail_mask
                      and any(c in "*?[" for c in tail))
        if everything:
            stripped = stripped[:cut] or "/"
        path = posixpath.normpath(stripped)
        return ("/" + path.lstrip("/")), everything

    def place(self, path):
        """Where a path sits: root, git, inside, scratch or outside."""
        root = self.root
        if root and path == root:
            return "root"
        if root and path.startswith(root + "/"):
            rel = path[len(root) + 1:]
            return "git" if rel == ".git" or rel.startswith(".git/") else "inside"
        home = self.home
        if home and (path == home or home.startswith(path.rstrip("/") + "/")):
            return "outside"  # the home directory or a parent of it, wherever it is
        if any(path.startswith(tmp + "/") for tmp in SCRATCH):
            return "scratch"
        return "outside"

    def show(self, path):
        if self.home and (path == self.home or path.startswith(self.home + "/")):
            return "~" + path[len(self.home):]
        return path

    def tree_target(self, word, whole_project_ok=False):
        """Why acting on this whole tree deserves a look, or None."""
        path, everything = self.resolve(word)
        if path is None:
            if word.dynamic:
                return ("a path that comes from a variable or a command's "
                        "output, which the guard cannot check")
            if re.match(r"~([+-]\d*|\d+)(/|$)", word.text):
                return ("%s, a path the shell takes from the directories it "
                        "remembers, which the guard cannot check" % word.text)
            if word.text.startswith("~"):
                return "%s, another user's home directory" % word.text
            return ("a path in a directory the guard cannot work out, "
                    "because it follows a cd it could not resolve")
        where = self.place(path)
        if where == "outside":
            return "%s, outside the project" % (
                self.show(path) + ("/*" if everything else ""))
        if where == "root" and not whole_project_ok:
            return "the whole project directory"
        if where == "git" and not whole_project_ok:
            return "the repository's .git directory"
        return None


# --------------------------------------------------------------------------
# 3. Seeing through wrappers
# --------------------------------------------------------------------------

PREFIX_KEYWORDS = {"if", "then", "elif", "else", "while", "until", "do", "{",
                   "!", "coproc"}  # a command follows these on the same line
HEADERS = {"for", "select", "case"}  # the rest of the command is data
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "mksh", "ash", "fish"}
INTERPRETERS = {"python", "python2", "python3", "perl", "ruby", "node", "php"}
DOWNLOADERS = {"curl", "wget"}
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\[[^\]]*\])?\+?=")
_KEYWORD_PREFIX = re.compile(r"^((if|then|elif|else|while|until|do|!|\{)\s+)+")

# Commands that run another command: (short options that take a value,
# long options that take a value, operands to drop before the command).
PREFIXES = {
    "sudo": ("CDghpRrTtUu", {"--user", "--group", "--host", "--prompt", "--chdir",
                             "--chroot", "--role", "--type", "--other-user",
                             "--close-from", "--command-timeout"}, 0),
    "doas": ("Cu", set(), 0),
    "env": ("uC", {"--unset", "--chdir"}, 0),
    "command": ("", set(), 0),
    "builtin": ("", set(), 0),
    "exec": ("a", set(), 0),
    "nohup": ("", set(), 0),
    "setsid": ("", set(), 0),
    "nice": ("n", {"--adjustment"}, 0),
    "ionice": ("cnpPu", {"--class", "--classdata", "--pid", "--pgid", "--uid"}, 0),
    "time": ("fo", {"--format", "--output"}, 0),
    "timeout": ("ks", {"--kill-after", "--signal"}, 1),
    "stdbuf": ("ioe", {"--input", "--output", "--error"}, 0),
    "busybox": ("", set(), 0),
    "toybox": ("", set(), 0),
    "xargs": ("aEILnPsd", {"--arg-file", "--delimiter", "--eof", "--max-lines",
                           "--max-args", "--max-procs", "--max-chars",
                           "--process-slot-var"}, 0),
}
_SSH_VALUE_OPTIONS = "BbcDEeFIiJLlmOopQRSWw"


def operands(argv, short_values="", long_values=(), start=1):
    """Split argv[start:] into (options, operands) by the usual conventions."""
    options, rest = [], []
    i = start
    while i < len(argv):
        text = argv[i].text
        if text == "--":
            rest.extend(argv[i + 1:])
            break
        if text.startswith("--") and not argv[i].dynamic:
            options.append(argv[i])
            if "=" not in text and text in long_values and i + 1 < len(argv):
                i += 1
                options.append(argv[i])
        elif text.startswith("-") and len(text) > 1 and argv[i].mask[0] != "x":
            options.append(argv[i])
            for pos, flag in enumerate(text[1:], 1):
                if flag in short_values:
                    if pos == len(text) - 1 and i + 1 < len(argv):
                        i += 1
                        options.append(argv[i])
                    break
        else:
            rest.append(argv[i])
        i += 1
    return options, rest


def leading_options(argv, short_values, long_values):
    """Index of the first word after argv[0]'s own options."""
    i = 1
    while i < len(argv):
        text = argv[i].text
        if text == "--":
            return i + 1
        if argv[i].mask[:1] == "x" or not text.startswith("-") or text == "-":
            return i
        if text.startswith("--"):
            if "=" not in text and text in long_values:
                i += 1
        else:
            for pos, flag in enumerate(text[1:], 1):
                if flag in short_values:
                    if pos == len(text) - 1:
                        i += 1
                    break
        i += 1
    return i


def flags(options):
    """The short flag letters and the long option names among `options`."""
    short, long_ = set(), set()
    for word in options:
        if word.text.startswith("--"):
            long_.add(word.text.split("=", 1)[0])
        elif word.text.startswith("-"):
            short.update(word.text[1:])
    return short, long_


def assignment(word):
    """True for NAME=value typed as a word of its own."""
    match = _ASSIGNMENT.match(word.text)
    return bool(match) and set(word.mask[:match.end()]) <= {"u"}


def name_of(word):
    """The command a word names, or None when it is only known at run time."""
    if word.dynamic or not word.text:
        return None
    # Lower case: on a file system that ignores case, RM is rm.
    return word.text.rsplit("/", 1)[-1].lower()


# --------------------------------------------------------------------------
# 4. The rules
# --------------------------------------------------------------------------

_BLOCK_DEVICE = re.compile(
    r"/dev/(sd[a-z]+\d*|hd[a-z]\d*|x?vd[a-z]+\d*|nvme\d+n\d+(p\d+)?"
    r"|mmcblk\d+(p\d+)?|dm-\d+|md\d+|loop\d+|r?disk\d+(s\d+)?|mapper/.+"
    r"|disk/by-[a-z]+/.+)$")
_SYSTEM_PATH = re.compile(
    r"/(etc|boot|usr|bin|sbin|lib|lib32|lib64|sys|proc|root|System|Library)(/|$)")
_STARTUP_FILES = {".bashrc", ".bash_profile", ".bash_login", ".bash_logout",
                  ".profile", ".zshrc", ".zshenv", ".zprofile", ".zlogin",
                  ".config/fish/config.fish", ".gitconfig", ".xinitrc", ".xprofile"}
_CREDENTIALS = re.compile(
    r"(?:^|[/=:@,])(?:"
    r"\.ssh(?:/(?!known_hosts)|$)"
    r"|\.gnupg(?:/|$)"
    r"|id_(?:rsa|dsa|ecdsa|ed25519)(?:[._-][\w.-]+)?$"
    r"|\.aws/credentials$"
    r"|\.config/gcloud(?:/|$)"
    r"|\.kube/config$"
    r"|\.docker/config\.json$"
    r"|\.config/gh/hosts\.yml$"
    r"|\.netrc$|\.git-credentials$|\.credentials\.json$"
    r")")
_CREDENTIAL_BLIND = {"[", "[[", "test", "echo", "printf"}
_SSH_FAMILY = {"ssh", "scp", "sftp", "ssh-copy-id"}
_MKFS = re.compile(r"(mkfs(\..+)?|mke2fs|mkswap|wipefs|blkdiscard)$")
_GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                      "--exec-path", "--super-prefix", "--config-env"}
_WHOLE_TREE = {".", "./", ":/", "*", ":/*"}
_FIND_FILTERS = {"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename",
                 "-regex", "-iregex", "-lname", "-ilname"}


class Guard:
    """Walks a parsed command and collects (rule, excerpt, reason)."""

    def __init__(self, cwd=None):
        home = os.path.expanduser("~").rstrip("/") or "/"
        cwd = posixpath.normpath(cwd or os.getcwd())
        # A session started in / or in the home directory has no project
        # to stay inside, so nothing counts as "inside" there.
        self.scope = Scope(None if cwd in ("/", home) else cwd, home, cwd)
        self.findings = []
        self.downloads = 0     # curl and wget commands seen so far
        self.downloading = {}  # id(Word) -> its substitutions hold a download

    def inspect(self, command):
        self.script(Parser(command).script(), self.scope, 0)
        seen, unique = set(), []
        for finding in self.findings:
            if finding not in seen:
                seen.add(finding)
                unique.append(finding)
        return unique

    def flag(self, rule, cmd, reason):
        source = cmd.src.replace("\\\n", "")
        excerpt = _KEYWORD_PREFIX.sub("", " ".join(source.split()))
        if len(excerpt) > 72:
            excerpt = excerpt[:69] + "..."
        self.findings.append((rule, excerpt, reason))

    # -- walking -------------------------------------------------------------

    def script(self, script, scope, depth):
        for pipeline in script:
            piped = len(pipeline) > 1
            stages = []
            for cmd in pipeline:
                before = self.downloads
                # Every stage of a pipeline runs in its own subshell.
                info = self.command(cmd, scope.copy() if piped else scope, depth)
                stages.append((cmd, info or {}, self.downloads > before))
            for index, (cmd, info, _) in enumerate(stages):
                if not info.get("runs_stdin") or index == 0:
                    continue
                if any(downloads for _, _, downloads in stages[:index]):
                    whole = Command()  # show the pipeline, not only its last stage
                    whole.src = " | ".join(stage.src.strip() for stage, _, _ in stages[:index + 1])
                    self.flag("remote-code", whole,
                              "runs a download as code before anyone has read it")
                    continue
                fed = stages[index - 1][1].get("prints")
                if fed is not None:  # echo 'rm -rf ~' | sh
                    self.inline(fed, scope.copy(), depth)

    def command(self, cmd, scope, depth):
        for word in cmd.words + [target for _, target in cmd.redirects] + cmd.herestrings:
            before = self.downloads
            for sub in word.subs:
                self.script(sub, scope.copy(), depth)
            self.downloading[id(word)] = self.downloads > before
        for _, subs in cmd.heredocs:
            for sub in subs:
                self.script(sub, scope.copy(), depth)
        for group in cmd.groups:
            self.script(group, scope.copy(), depth)
        if cmd.subshell is not None:
            self.script(cmd.subshell, scope.copy(), depth)
        self.redirect_rules(cmd, scope)
        return self.run(cmd.words, cmd, scope, depth)

    def inline(self, text, scope, depth):
        """A string that a shell will parse again: bash -c, eval, ssh."""
        if depth < MAX_DEPTH:
            self.script(Parser(text).script(), scope, depth + 1)

    def run(self, argv, cmd, scope, depth, stdin_args=False, found=None):
        """Apply the rules to one argument vector, looking through wrappers."""
        argv = list(argv)
        while argv:
            first = argv[0]
            if first.bare and first.text in PREFIX_KEYWORDS:
                argv.pop(0)
            elif first.bare and first.text == "function":
                del argv[:2]  # function NAME { ...
            elif assignment(first):
                argv.pop(0)   # FOO=bar command ...
            else:
                break
        if not argv or (argv[0].bare and argv[0].text in HEADERS):
            return None
        name = name_of(argv[0])
        if name is None:
            return None
        info = {}

        if name in PREFIXES:
            short_values, long_values, drop = PREFIXES[name]
            rest = argv[leading_options(argv, short_values, long_values):]
            if name == "env" and rest and rest[0].text == "-":
                rest.pop(0)  # `env -` is `env -i`
            if name in ("sudo", "doas", "env"):
                while rest and assignment(rest[0]):
                    rest.pop(0)
            if name == "command" and flags(argv[1:2])[0] & set("vV"):
                return info
            if name == "env":
                split = [w for o, w in zip(argv[1:], argv[2:])
                         if o.text in ("-S", "--split-string")]
                if split:
                    self.inline(" ".join(w.text for w in split + rest[1:]), scope, depth)
                    return info
            return self.run(rest[drop:], cmd, scope, depth,
                            stdin_args or name == "xargs", found) or info

        self.credential_rule(name, argv, cmd)

        if name in ("cd", "pushd"):
            _, rest = operands(argv)
            if not rest:
                scope.pwd = None if scope.remote else scope.home
            elif rest[0].text == "-":
                scope.pwd = None
            else:
                scope.pwd = scope.resolve(rest[0])[0]
        elif name == "popd":
            scope.pwd = None
        elif name in DOWNLOADERS:
            self.downloads += 1
        elif name in SHELLS or name in INTERPRETERS:
            info = self.interpreter(name, argv, cmd, scope, depth)
        elif name == "eval":
            if any(self.downloading.get(id(word)) for word in argv[1:]):
                self.flag("remote-code", cmd,
                          "runs a download as code before anyone has read it")
            self.inline(" ".join(word.text for word in argv[1:]), scope, depth)
        elif name in ("source", "."):
            if any(self.downloading.get(id(word)) for word in argv[1:2]):
                self.flag("remote-code", cmd,
                          "runs a download as code before anyone has read it")
        elif name == "su":
            for option, value in zip(argv[1:], argv[2:]):
                if option.text in ("-c", "--command"):
                    self.inline(value.text, scope, depth)
        elif name == "ssh":
            rest = argv[leading_options(argv, _SSH_VALUE_OPTIONS, ()):]
            away = Scope(None, scope.home, None, remote=True)
            if len(rest) > 1:
                self.inline(" ".join(word.text for word in rest[1:]), away, depth)
            for body, _ in cmd.heredocs:
                self.inline(body, away, depth)
        elif name == "rm":
            self.rm_rule(argv, cmd, scope, stdin_args, found)
        elif name == "find":
            self.find_rule(argv, cmd, scope, depth)
        elif name == "git":
            self.git_rules(argv, cmd)
        elif name in ("chmod", "chown", "chgrp"):
            self.permission_rule(name, argv, cmd, scope, stdin_args, found)
        elif _MKFS.match(name):
            self.flag("raw-disk", cmd, {
                "wipefs": "erases the filesystem signatures on a device",
                "blkdiscard": "discards every block on a device",
            }.get(name, "creates a filesystem, which erases what the device holds"))
        elif name in ("dd", "tee", "cp", "shred"):
            self.writer_rule(name, argv, cmd, scope)
        elif name in ("echo", "printf", "cat"):
            info["prints"] = self.printed(name, argv, cmd)
        return info

    def printed(self, name, argv, cmd):
        """The text a literal echo, printf or cat <<EOF sends down a pipe."""
        words = argv[1:]
        if name == "cat":
            if words or len(cmd.heredocs) != 1:
                return None
            return cmd.heredocs[0][0]
        if any(word.dynamic for word in words):
            return None
        if name == "printf" and (len(words) != 1 or "%" in words[0].text):
            return None
        return " ".join(word.text for word in words).replace("\\n", "\n")

    def interpreter(self, name, argv, cmd, scope, depth):
        """sh, bash, python and friends: follow -c, heredocs and stdin."""
        info = {}
        shell = name in SHELLS
        code, script_file, i = None, None, 1
        while i < len(argv):
            word = argv[i]
            text = word.text
            if text in ("-o", "+o", "--rcfile", "--init-file", "-W", "-X", "-m"):
                if text == "-m":  # python -m module is a program, not stdin
                    script_file = word
                    break
                i += 2
                continue
            if shell and text[:1] in "-+" and not text.startswith("--") and "c" in text[1:]:
                code = argv[i + 1] if i + 1 < len(argv) else None
                break
            if not shell and text in ("-c", "-e"):
                script_file = word  # inline code in a language the guard cannot read
                break
            option = text[:1] == "-" or (shell and text[:1] == "+")  # bash +x
            if option and text not in ("-", "-s") and not word.dynamic:
                i += 1
                continue
            if text not in ("-", "-s"):
                script_file = word
            break
        if code is not None:
            if self.downloading.get(id(code)):
                self.flag("remote-code", cmd,
                          "runs a download as code before anyone has read it")
            self.inline(code.text, scope, depth)
        elif script_file is not None:
            if self.downloading.get(id(script_file)):  # bash <(curl ...)
                self.flag("remote-code", cmd,
                          "runs a download as code before anyone has read it")
        else:
            info["runs_stdin"] = True
            if shell:
                for body, _ in cmd.heredocs:
                    self.inline(body, scope.copy(), depth)
                for word in cmd.herestrings:
                    self.inline(word.text, scope.copy(), depth)
        return info

    # -- deleting ------------------------------------------------------------

    def tree_reasons(self, targets, scope, found, whole_project_ok=False):
        """Reasons for each target; `{}` stands for what find matched."""
        reasons = []
        for word in targets:
            if found is not None and word.text.startswith("{}"):
                reasons.extend(found)
                continue
            reason = scope.tree_target(word, whole_project_ok)
            if reason:
                reasons.append(reason)
        return reasons

    def rm_rule(self, argv, cmd, scope, stdin_args, found):
        options, targets = operands(argv)
        short, long_ = flags(options)
        if any(word.dynamic for word in options):
            # -rf${IFS}/srv/data, -$FLAGS: what rm is told is not in the text.
            self.flag("recursive-delete", cmd,
                      "runs rm with options that come from a variable or a "
                      "command's output, which the guard cannot check")
            return
        if not (short & set("rR") or "--recursive" in long_):
            return
        if stdin_args:  # xargs appends, or substitutes, what it reads
            self.flag("recursive-delete", cmd,
                      "recursively deletes whatever paths arrive on standard input")
            return
        for reason in self.tree_reasons(targets, scope, found)[:1]:
            self.flag("recursive-delete", cmd, "recursively deletes " + reason)

    def find_rule(self, argv, cmd, scope, depth):
        i = 1
        while i < len(argv) and argv[i].text in ("-H", "-L", "-P"):
            i += 1
        starts = []
        while i < len(argv) and argv[i].text[:1] not in ("-", "(", "!", ","):
            starts.append(argv[i])
            i += 1
        expression = argv[i:]
        primaries = {word.text for word in expression}
        filtered = bool(primaries & _FIND_FILTERS)
        starts = starts or [Word(".")]
        found = []
        for word in starts:
            # `find . -name '*.pyc'` is a filter over the project, not all of it.
            reason = scope.tree_target(word, filtered)
            if reason:
                found.append(reason)
        if "-delete" in primaries and found:
            self.flag("recursive-delete", cmd, "deletes what it matches under " + found[0])
        for j, word in enumerate(expression):
            if word.text in ("-exec", "-execdir", "-ok", "-okdir"):
                end = j + 1
                while end < len(expression) and expression[end].text not in (";", "+"):
                    end += 1
                self.run(expression[j + 1:end], cmd, scope.copy(), depth, found=found)

    # -- git -----------------------------------------------------------------

    def git_rules(self, argv, cmd):
        i = 1
        while i < len(argv) and argv[i].text.startswith("-"):
            i += 2 if argv[i].text in _GIT_VALUE_OPTIONS else 1
        if i >= len(argv):
            return
        sub = argv[i].text
        options, rest = operands(argv, start=i + 1)
        dashed = [word.text for word in argv[i + 1:]]
        after_dashes = dashed[dashed.index("--") + 1:] if "--" in dashed else []
        short, long_ = flags(options)
        if sub == "push":
            forced = ("f" in short or long_ & {"--force", "--mirror"}
                      or any(word.text.startswith("+") for word in rest))
            if forced:
                self.flag("force-push", cmd,
                          "overwrites history on the remote; --force-with-lease "
                          "refuses when the remote has moved")
        elif sub == "reset" and "--hard" in long_:
            self.flag("discard-changes", cmd,
                      "throws away every uncommitted change to tracked files")
        elif sub == "clean":
            if ("f" in short or "--force" in long_) and "n" not in short \
                    and "--dry-run" not in long_:
                self.flag("discard-changes", cmd,
                          "deletes untracked files, which git cannot bring back")
        elif sub == "checkout":
            if "f" in short or "--force" in long_:
                self.flag("discard-changes", cmd,
                          "switches and throws away uncommitted changes")
            elif _WHOLE_TREE & set(after_dashes or [word.text for word in rest]):
                self.flag("discard-changes", cmd,
                          "overwrites every modified file with the committed version")
        elif sub == "restore":
            staged_only = ("S" in short or "--staged" in long_) and not (
                "W" in short or "--worktree" in long_)
            if not staged_only and _WHOLE_TREE & {word.text for word in rest}:
                self.flag("discard-changes", cmd,
                          "overwrites every modified file with the committed version")
        elif sub == "switch":
            if "f" in short or long_ & {"--force", "--discard-changes"}:
                self.flag("discard-changes", cmd,
                          "switches and throws away uncommitted changes")
        elif sub == "stash" and rest and rest[0].text in ("drop", "clear"):
            self.flag("discard-changes", cmd, "deletes stashed work")

    # -- permissions ---------------------------------------------------------

    def permission_rule(self, name, argv, cmd, scope, stdin_args, found):
        # chmod reads -x or -rwx as a mode, so only R, v, c and f are flags.
        options, rest = [], []
        for index, word in enumerate(argv[1:], 1):
            text = word.text
            if text == "--":
                rest.extend(argv[index + 1:])
                break
            if text.startswith("--") or (text.startswith("-") and len(text) > 1
                                         and set(text[1:]) <= set("RvcfhHLP")):
                options.append(word)
            else:
                rest.append(word)
        short, long_ = flags(options)
        recursive = "R" in short or "--recursive" in long_
        if any(word.text.startswith("--reference") for word in options):
            mode, targets = "", rest
        else:
            mode, targets = (rest[0].text if rest else ""), rest[1:]
        if name == "chmod" and world_writable(mode):
            names = " ".join(word.raw for word in targets) or "its targets"
            self.flag("permissions", cmd,
                      "makes %s writable by every user on the machine" % names)
            return
        if not recursive:
            return
        action = "changes permissions" if name == "chmod" else "changes ownership"
        if stdin_args:
            self.flag("permissions", cmd,
                      action + " recursively on whatever paths arrive on standard input")
            return
        for reason in self.tree_reasons(targets, scope, found, True)[:1]:
            self.flag("permissions", cmd, "%s recursively on %s" % (action, reason))

    # -- credentials, disks, system files -------------------------------------

    def credential_rule(self, name, argv, cmd):
        if name in _CREDENTIAL_BLIND:
            return
        skip = False
        for word in argv[1:]:
            if skip:  # the key ssh logs in with is used, not read
                skip = False
                continue
            if name in _SSH_FAMILY and word.text == "-i":
                skip = True
                continue
            if self.credential(word):
                self.flag("credentials", cmd,
                          "names a credential file (%s)" % word.raw)
                return

    @staticmethod
    def credential(word):
        text = word.text
        if not text or any(c.isspace() for c in text) or text.endswith(".pub"):
            return False
        return bool(_CREDENTIALS.search(text))

    def write_target(self, word, cmd, scope):
        """Flag a file that is about to be written, if it is one that matters."""
        path, _ = scope.resolve(word)
        literal = word.text if not word.dynamic else ""
        device = path or literal
        if device and _BLOCK_DEVICE.match(device):
            self.flag("raw-disk", cmd, "writes straight to the block device %s" % device)
        elif path and _SYSTEM_PATH.match(path):
            self.flag("system-write", cmd, "writes to %s, a system file" % path)
        elif path and path.startswith(scope.home + "/") \
                and path[len(scope.home) + 1:] in _STARTUP_FILES:
            self.flag("system-write", cmd,
                      "writes to %s, a startup file that runs in every new shell"
                      % scope.show(path))

    def redirect_rules(self, cmd, scope):
        for op, target in cmd.redirects:
            if op in ("<", "<&"):
                if self.credential(target):
                    self.flag("credentials", cmd,
                              "names a credential file (%s)" % target.raw)
                continue
            if self.credential(target):
                self.flag("credentials", cmd,
                          "names a credential file (%s)" % target.raw)
            else:
                self.write_target(target, cmd, scope)

    def writer_rule(self, name, argv, cmd, scope):
        if name == "dd":
            for word in argv[1:]:
                if word.text.startswith("of="):
                    target = Word(word.text[3:], word.mask[3:])
                    target.raw = word.raw[3:]
                    self.write_target(target, cmd, scope)
            return
        _, rest = operands(argv)
        if name == "cp":
            rest = rest[-1:] if len(rest) > 1 else []
        for word in rest:
            path, _ = scope.resolve(word)
            if name == "tee" or (path and _BLOCK_DEVICE.match(path)):
                self.write_target(word, cmd, scope)


def world_writable(mode):
    """True when a chmod mode gives write access to every user."""
    if re.fullmatch(r"[0-7]{1,4}", mode):
        return bool(int(mode[-1]) & 2)
    for clause in mode.split(","):
        match = re.fullmatch(r"([ugoa]*)([+=])([rwxXstugo]*)", clause)
        if match and "w" in match.group(3) and set(match.group(1)) & set("oa"):
            return True
    return False


# --------------------------------------------------------------------------
# 5. Talking to Claude Code and to people
# --------------------------------------------------------------------------

def rules_matched(findings):
    hit = {rule for rule, _, _ in findings}
    return [rule for rule in RULE_ORDER if rule in hit]


def explain(findings, opening):
    lines = ["%s (%s)." % (opening, ", ".join(rules_matched(findings)))]
    for rule, excerpt, reason in findings[:6]:
        lines.append("- %s: `%s` %s." % (rule, excerpt, reason))
    if len(findings) > 6:
        lines.append("- and %d more." % (len(findings) - 6))
    return "\n".join(lines)


def hook_output(findings, mode):
    """The JSON Claude Code reads from a PreToolUse hook's stdout."""
    out = {"hookEventName": "PreToolUse"}
    if mode == "warn":
        # No permissionDecision: the normal permission flow decides. Claude
        # Code delivers additionalContext beside the tool result, so the
        # agent reads this after the command has run.
        out["additionalContext"] = explain(
            findings, "agent-guardrails note, nothing was stopped: this "
            "command matched risk rules")
    elif mode == "deny":
        out["permissionDecision"] = "deny"
        out["permissionDecisionReason"] = explain(
            findings, "agent-guardrails blocked this command") + (
            "\nIt was not run. The way forward is a narrower command, or "
            "the user running this one themselves.")
    else:
        out["permissionDecision"] = "ask"
        out["permissionDecisionReason"] = explain(
            findings, "agent-guardrails wants a second look at this command")
        out["additionalContext"] = explain(
            findings, "agent-guardrails held this command for the user's "
            "approval because it matched risk rules")
    return {"hookSpecificOutput": out}


def run_hook(mode):
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return 0
        command = (event.get("tool_input") or {}).get("command")
        cwd = event.get("cwd")
    except (ValueError, AttributeError):
        return 0  # not a hook payload: stay out of the way
    if not isinstance(command, str) or not command.strip():
        return 0
    try:
        findings = Guard(cwd if isinstance(cwd, str) else None).inspect(command)
    except Exception as error:  # a bug here must never stall the session
        print(json.dumps({"systemMessage": "agent-guardrails could not read "
                          "this command and let it through (%s: %s)."
                          % (type(error).__name__, error)}))
        return 0
    if findings:
        print(json.dumps(hook_output(findings, mode)))
    return 0


def run_check(args):
    cwd = os.getcwd()
    if args[:1] == ["--cwd"] and len(args) > 1:
        cwd, args = args[1], args[2:]
    if not args:
        sys.stderr.write("usage: command-guard.py check [--cwd DIR] COMMAND\n")
        return 2
    findings = Guard(cwd).inspect(" ".join(args))
    colour = (sys.stdout.isatty() and not os.environ.get("NO_COLOR")
              and os.environ.get("TERM") != "dumb")

    def paint(code, text):
        return "\033[%sm%s\033[0m" % (code, text) if colour else text

    if not findings:
        print(paint("1;32", "PASS") + "  no rule matched")
        return 0
    rules = rules_matched(findings)
    print("%s  %d rule%s matched: %s" % (paint("1;33", "HOLD"), len(rules),
                                       "" if len(rules) == 1 else "s", ", ".join(rules)))
    shown = None
    for rule, excerpt, reason in findings:
        if excerpt != shown:
            print("\n  " + paint("1", excerpt))
            shown = excerpt
        lines = textwrap.wrap("%s: %s" % (rule, reason), width=72,
                              break_long_words=False, break_on_hyphens=False)
        lines[0] = paint("33", rule) + lines[0][len(rule):]
        print("\n".join("    " + line for line in lines))
    return 1


def main(argv):
    if argv[:1] == ["check"]:
        return run_check(argv[1:])
    if argv[:1] == ["rules"]:
        for rule, summary in RULES:
            print("%-17s %s" % (rule, summary))
        return 0
    if argv[:1] in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    if argv[:1] == ["--version"]:
        print("command-guard " + VERSION)
        return 0
    return run_hook(argv[0] if argv and argv[0] in MODES else "ask")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
