#!/usr/bin/env python3
"""Install agent-guardrails into a project or for your user, or take it out.

    python3 install.py                    into the project in this directory
    python3 install.py --project DIR      into the project in DIR
    python3 install.py --user             for every project of this user
    python3 install.py --uninstall        take out what an install added

    python3 install.py [options] [PART ...]

Parts. With none named, the first three are installed.

    hook       the command guard and its entry in settings.json
    agents     the reviewer and verifier subagents
    rules      rules/delegation.md, which tells a session when to use them
    sessions   the claude-sessions command, in PREFIX/bin
    launcher   the claude launcher, in PREFIX/share/agent-guardrails/launcher

Options.

    --mode ask|warn|deny   what the hook does with a match (default: ask)
    --prefix DIR           where sessions and launcher go (default: ~/.local)
    --force                on install, replace a file of yours with the same name
    --uninstall            remove the named parts, or the first three

The hook, agents and rules go into DIR/.claude, or with --user into
$CLAUDE_CONFIG_DIR (default ~/.claude). An existing settings.json keeps
everything it has; one hook entry is added to it. Every file written is
recorded with its checksum in agent-guardrails.json beside it, so an uninstall
removes exactly those files and leaves any you have edited since.

Nothing is downloaded, nothing outside the folders above is touched, and no
shell startup file is edited. Python 3.9 or later, standard library only.
"""
import hashlib
import json
import os
import re
import stat
import sys

KIT = os.path.dirname(os.path.realpath(__file__))
SCHEMA = "https://json.schemastore.org/claude-code-settings.json"
HOOK = "hooks/command-guard.py"
OLD_HOOK = "hooks/advisory-guard.sh"
MODES = ("ask", "warn", "deny")

# part: (which root, [(file in the kit, file under the root, executable)])
PARTS = {
    "hook": ("config", [(".claude/" + HOOK, HOOK, False)]),
    "agents": ("config", [(".claude/agents/reviewer.md", "agents/reviewer.md", False),
                          (".claude/agents/verifier.md", "agents/verifier.md", False)]),
    "rules": ("config", [(".claude/rules/delegation.md", "rules/delegation.md", False)]),
    "sessions": ("prefix", [("bin/claude-sessions", "bin/claude-sessions", True)]),
    "launcher": ("prefix", [("bin/claude", "share/agent-guardrails/launcher/claude", True)]),
}
DEFAULT_PARTS = ("hook", "agents", "rules")
MANIFEST = {"config": "agent-guardrails.json",
            "prefix": "share/agent-guardrails/manifest.json"}


class Stop(Exception):
    """A problem to report; nothing has been changed when it is raised."""


def version():
    with open(os.path.join(KIT, ".claude", HOOK), encoding="utf-8") as handle:
        return re.search(r'^VERSION = "([^"]+)"', handle.read(), re.M).group(1)


def checksum(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def write(path, data, mode=None):
    """Write bytes to `path` in one step. A symlink stays a symlink: the file
    it points to is the one replaced."""
    path = os.path.realpath(path)
    if mode is None and os.path.exists(path):
        mode = stat.S_IMODE(os.stat(path).st_mode)
    temporary = path + ".agent-guardrails-tmp"
    with open(temporary, "wb") as handle:
        handle.write(data)
    if mode is not None:
        os.chmod(temporary, mode)
    os.replace(temporary, path)


# --------------------------------------------------------------------------
# settings.json
# --------------------------------------------------------------------------

class Settings:
    """One settings.json, read strictly and written back in its own layout."""

    def __init__(self, path):
        self.path = path
        self.exists = os.path.exists(path)
        self.indent = 2
        self.newline = True
        self.data = {}
        if not self.exists:
            return
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        try:
            self.data = json.loads(text) if text.strip() else {}
        except ValueError as error:
            raise Stop("%s is not valid JSON (%s)" % (path, error))
        found = re.search(r'^([ \t]+)"', text, re.M)
        if found:
            self.indent = found.group(1) if "\t" in found.group(1) else len(found.group(1))
        self.newline = text.endswith("\n") or not text
        hooks = self.data.get("hooks", {}) if isinstance(self.data, dict) else None
        groups = hooks.get("PreToolUse", []) if isinstance(hooks, dict) else None
        if not isinstance(groups, list) or not all(
                isinstance(group, dict) and isinstance(group.get("hooks", []), list)
                for group in groups):
            raise Stop("%s does not have the shape of a Claude Code settings file" % path)
        self.before = json.dumps(self.data, sort_keys=True)

    @staticmethod
    def ours(handler):
        if not isinstance(handler, dict):
            return False
        words = [handler.get("command")] + list(handler.get("args") or [])
        text = " ".join(word for word in words if isinstance(word, str))
        return any(os.path.basename(name) in text for name in (HOOK, OLD_HOOK))

    def groups(self):
        return self.data.get("hooks", {}).get("PreToolUse", [])

    def has_hook(self):
        return any(self.ours(handler) for group in self.groups()
                   for handler in group.get("hooks", []))

    def drop_hook(self, replacement=None):
        """Take our entry out of every group; put `replacement` where the
        first one was. Returns the replacement if it found no place."""
        for group in self.groups():
            kept = []
            for handler in group.get("hooks", []):
                if not self.ours(handler):
                    kept.append(handler)
                elif replacement is not None:
                    kept.append(replacement)
                    replacement = None
            if "hooks" in group:
                group["hooks"] = kept
        return replacement

    def set_hook(self, handler):
        if not self.exists:
            self.data = {"$schema": SCHEMA}
        left = self.drop_hook(handler)
        self.prune()
        if left is not None:
            hooks = self.data.setdefault("hooks", {})
            hooks.setdefault("PreToolUse", []).append({"matcher": "Bash", "hooks": [left]})

    def remove_hook(self):
        self.drop_hook()
        self.prune()

    def prune(self):
        hooks = self.data.get("hooks")
        if not isinstance(hooks, dict) or "PreToolUse" not in hooks:
            return
        hooks["PreToolUse"] = [group for group in hooks["PreToolUse"] if group.get("hooks")]
        if not hooks["PreToolUse"]:
            del hooks["PreToolUse"]
        if not hooks:
            del self.data["hooks"]

    def changed(self):
        return not self.exists or json.dumps(self.data, sort_keys=True) != self.before

    def only_ours_left(self):
        return self.data in ({}, {"$schema": SCHEMA})

    def text(self):
        text = json.dumps(self.data, indent=self.indent, ensure_ascii=False)
        return (text + ("\n" if self.newline else "")).encode("utf-8")


# --------------------------------------------------------------------------
# One place files go: a .claude folder, or the prefix
# --------------------------------------------------------------------------

class Root:
    def __init__(self, kind, path):
        self.kind = kind
        self.path = path
        self.manifest_path = os.path.join(path, MANIFEST[kind])
        self.files = {}     # file under the root: checksum as installed
        self.settings = False  # settings.json did not exist before the install
        self.dirs = []      # directories the install had to create
        if os.path.exists(self.manifest_path):
            try:
                with open(self.manifest_path, encoding="utf-8") as handle:
                    record = json.load(handle)
                self.files = dict(record.get("files", {}))
                self.settings = bool(record.get("settings_created"))
                self.dirs = list(record.get("directories", []))
            except (ValueError, AttributeError) as error:
                raise Stop("%s is not readable (%s)" % (self.manifest_path, error))

    def target(self, relative):
        return os.path.join(self.path, *relative.split("/"))

    def state(self, relative, source=None):
        """missing, same (as the kit's file), ours (as installed, unedited)
        or yours (anything else)."""
        target = self.target(relative)
        if not os.path.lexists(target):
            return "missing"
        if not os.path.isfile(target):
            return "yours"
        current = checksum(target)
        if source is not None and current == checksum(source):
            return "same"
        if self.files.get(relative) == current:
            return "ours"
        return "yours"

    def put(self, relative, data, mode=None):
        """Write a file under the root, noting each directory made for it."""
        folder = os.path.dirname(os.path.realpath(self.target(relative)))
        missing = []
        while not os.path.isdir(folder):
            missing.append(folder)
            folder = os.path.dirname(folder)
        for folder in reversed(missing):
            os.mkdir(folder)
            self.dirs.append(os.path.relpath(folder, self.path).replace(os.sep, "/"))
        write(self.target(relative), data, mode)

    def finish(self):
        """Write the record of what is installed, or, when nothing is left,
        remove it and the directories the install made."""
        if self.files or self.settings:
            record = {"name": "agent-guardrails", "version": version(),
                      "files": dict(sorted(self.files.items())),
                      "settings_created": self.settings,
                      "directories": sorted(set(self.dirs))}
            self.put(MANIFEST[self.kind], (json.dumps(record, indent=2) + "\n").encode("utf-8"))
            if sorted(set(self.dirs)) != record["directories"]:
                self.finish()  # the record's own directory was new
            return
        if os.path.exists(self.manifest_path):
            os.remove(self.manifest_path)
        for folder in sorted(set(self.dirs), key=lambda name: (name != ".", len(name)),
                             reverse=True):
            try:
                os.rmdir(os.path.normpath(os.path.join(self.path, *folder.split("/"))))
            except OSError:
                pass  # not empty: something of yours is in it


def shown(path):
    """A path as a person would write it: relative to here, or from ~."""
    here = os.path.realpath(os.getcwd())
    home = os.path.realpath(os.path.expanduser("~"))
    full = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    if full == here or full.startswith(here + os.sep):
        return os.path.relpath(full, here)
    if full.startswith(home + os.sep):
        return os.path.join("~", os.path.relpath(full, home))
    return full


def say(action, path, note=""):
    print("  %-9s %s%s" % (action, shown(path), note))


def install(roots, parts, options):
    plan = []      # (root, source, relative, executable, state)
    refused = []
    for part in parts:
        kind, files = PARTS[part]
        for source, relative, executable in files:
            root = roots[kind]
            source = os.path.join(KIT, *source.split("/"))
            state = root.state(relative, source)
            if state == "yours" and not options["force"]:
                refused.append(root.target(relative))
            plan.append((root, source, relative, executable, state))
    settings = None
    if "hook" in parts:
        settings = Settings(roots["config"].target("settings.json"))
        settings.set_hook({"type": "command", "command": "python3",
                           "args": [options["hook_path"], options["mode"]],
                           "timeout": 10})
    if refused:
        raise Stop("these files exist and are not from agent-guardrails:\n    "
                   + "\n    ".join(refused)
                   + "\n  move them away, or pass --force to replace them")

    for root, source, relative, executable, state in plan:
        target = root.target(relative)
        if state == "same":
            say("unchanged", target)
        else:
            with open(source, "rb") as handle:
                root.put(relative, handle.read(), 0o755 if executable else 0o644)
            say({"missing": "added", "ours": "updated"}.get(state, "replaced"), target)
        root.files[relative] = checksum(target)
    if settings is not None:
        root = roots["config"]
        if os.path.lexists(root.target(OLD_HOOK)):
            say("note", root.target(OLD_HOOK),
                " is the 1.x hook; nothing runs it now, delete it when you like")
        if settings.changed():
            if not settings.exists:
                root.settings = True
            root.put("settings.json", settings.text())
            say("added" if not settings.exists else "merged", settings.path,
                " (PreToolUse hook on Bash, mode %s)" % options["mode"])
        else:
            say("unchanged", settings.path)
    for root in roots.values():
        root.finish()

    if settings is not None:
        print("\nClaude Code loads the hook in new sessions, and in a running one when it")
        print("sees settings.json change. To see what the guard makes of a command:")
        print("    python3 %s check 'rm -rf ~/'" % shown(roots["config"].target(HOOK)))
    if "sessions" in parts:
        print("\nclaude-sessions is in %s. Put that folder on PATH if it is not."
              % shown(os.path.dirname(roots["prefix"].target("bin/claude-sessions"))))
    if "launcher" in parts:
        folder = os.path.dirname(roots["prefix"].target(PARTS["launcher"][1][0][1]))
        print("\nThe launcher does nothing until its folder is on PATH ahead of the real")
        print("claude. To switch it on, add this line to your shell's startup file:")
        home = os.path.realpath(os.path.expanduser("~"))
        if folder.startswith(home + os.sep):
            folder = "$HOME/" + os.path.relpath(folder, home).replace(os.sep, "/")
        print('    export PATH="%s:$PATH"' % folder)
        print("From then on every interactive `claude` starts with")
        print("--dangerously-skip-permissions: Claude edits files and runs commands")
        print("without asking first. Read the README's launcher section before you do.")
    return 0


def uninstall(roots, parts, options):
    settings = None
    if "hook" in parts:
        settings = Settings(roots["config"].target("settings.json"))
    kept = False
    for part in parts:
        kind, files = PARTS[part]
        root = roots[kind]
        for source, relative, _ in files:
            source = os.path.join(KIT, *source.split("/"))
            target = root.target(relative)
            state = root.state(relative, source)
            if state == "missing":
                say("absent", target)
            elif state == "yours":
                say("kept", target, " (not as installed: edited, or yours)")
                kept = True
            else:
                os.remove(target)
                say("removed", target)
            root.files.pop(relative, None)
    if settings is not None and settings.exists:
        root = roots["config"]
        had = settings.has_hook()
        settings.remove_hook()
        if root.settings and settings.only_ours_left():
            os.remove(os.path.realpath(settings.path))
            say("removed", settings.path)
        elif had:
            write(settings.path, settings.text())
            say("restored", settings.path, " (hook entry taken out)")
        else:
            say("unchanged", settings.path)
        root.settings = False
    for root in roots.values():
        root.finish()
    if kept:
        print("\nA file that is not as it was installed is yours now; it was left in place.")
    if "launcher" in parts:
        print("\nIf the launcher's folder is on PATH in your shell's startup file, take")
        print("that line out as well.")
    return 0


def main(argv):
    options = {"mode": "ask", "force": False}
    project = None
    user = False
    prefix = None
    removing = False
    parts = []
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        if arg == "--version":
            print("agent-guardrails " + version())
            return 0
        if arg in ("--project", "--mode", "--prefix"):
            if not args:
                raise Stop("%s needs a value" % arg)
            value = args.pop(0)
            if arg == "--project":
                project = value
            elif arg == "--prefix":
                prefix = value
            elif value not in MODES:
                raise Stop("--mode is one of: " + ", ".join(MODES))
            else:
                options["mode"] = value
        elif arg == "--user":
            user = True
        elif arg == "--force":
            options["force"] = True
        elif arg == "--uninstall":
            removing = True
        elif arg in PARTS:
            if arg not in parts:
                parts.append(arg)
        else:
            raise Stop("unknown argument %r; parts are: %s" % (arg, ", ".join(PARTS)))
    if user and project is not None:
        raise Stop("--user and --project do not go together")
    parts = parts or list(DEFAULT_PARTS)

    home = os.path.expanduser("~")
    user_config = os.path.realpath(os.environ.get("CLAUDE_CONFIG_DIR")
                                   or os.path.join(home, ".claude"))
    roots = {}
    if any(PARTS[part][0] == "config" for part in parts):
        if user:
            config = user_config
            options["hook_path"] = os.path.join(config, *HOOK.split("/"))
        else:
            folder = os.path.realpath(project or os.getcwd())
            if not os.path.isdir(folder):
                raise Stop("%s is not a directory" % folder)
            config = os.path.join(folder, ".claude")
            if folder == KIT:
                raise Stop("this is the agent-guardrails folder itself; run the installer\n"
                           "  from your project, or name it with --project DIR")
            if os.path.realpath(config) == user_config:
                raise Stop("%s is your user configuration, not a project;\n"
                           "  use --user to install for every project" % config)
            options["hook_path"] = "${CLAUDE_PROJECT_DIR}/.claude/" + HOOK
        roots["config"] = Root("config", config)
    if any(PARTS[part][0] == "prefix" for part in parts):
        roots["prefix"] = Root("prefix", os.path.realpath(
            prefix or os.path.join(home, ".local")))

    where = " and ".join(shown(root.path) for root in roots.values())
    print("agent-guardrails %s: %s %s"
          % (version(), "removing from" if removing else "installing into", where))
    return (uninstall if removing else install)(roots, parts, options)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Stop as problem:
        sys.stdout.flush()
        sys.stderr.write("install.py: %s\n  nothing was changed\n" % problem)
        sys.exit(1)
