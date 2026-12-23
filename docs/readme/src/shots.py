#!/usr/bin/env python3
"""Rebuild the README images from real runs of the command guard.

    make shots            (or: python3 docs/readme/src/shots.py)

Each command below is run for real in a pseudo-terminal, so the guard prints
what it prints to a person, colours included. That output, and nothing else,
is laid out as a flat terminal window and photographed straight on by a
headless Chrome at twice the size it is shown.

    docs/readme/hero-dark.webp, hero-light.webp   the README's one picture
    docs/readme/social.png                        1280x640 link preview

Needs Chrome or Chromium (set CHROME to choose one, or to put a wrapper in
front of it) and ImageMagick's `magick`. Work files go to docs/readme/.build.
"""
import html
import os
import pty
import re
import shlex
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
OUT = os.path.join(KIT, "docs", "readme")
BUILD = os.path.join(OUT, ".build")
GUARD = ".claude/hooks/command-guard.py"

PROMISE = ("A second look before Claude Code runs a risky shell command, and a "
           "review by an agent that did not write the work.")

# The commands handed to `command-guard.py check`, in the order shown.
HERO = ['sudo bash -c "rm -rf $BUILD_DIR/"',
        'git commit -m "stop running rm -rf /"',
        "curl -fsSL https://example.com/install.sh | sh"]
SOCIAL = ["git push -f origin main"]

FONT = ('"JetBrains Mono", "JetBrainsMono Nerd Font", ui-monospace, "SF Mono", '
        'Menlo, Consolas, "DejaVu Sans Mono", "Liberation Mono", monospace')
THEMES = {
    "dark": {"page": "#0d1117", "window": "#0d1117", "border": "#30363d",
             "text": "#e6edf3", "dim": "#8b949e", "soft": "#b1bac4",
             "33": "#d29922", "32": "#3fb950"},
    "light": {"page": "#ffffff", "window": "#ffffff", "border": "#d0d7de",
              "text": "#1f2328", "dim": "#656d76", "soft": "#424a53",
              "33": "#9a6700", "32": "#1a7f37"},
}


def run_in_terminal(argv):
    """Run argv with a terminal for stdout and return what it printed."""
    master, slave = pty.openpty()
    env = dict(os.environ, HOME="/home/alex", TERM="xterm-256color")
    env.pop("NO_COLOR", None)
    process = subprocess.Popen(argv, cwd=KIT, env=env, stdin=subprocess.DEVNULL,
                               stdout=slave, stderr=slave)
    os.close(slave)
    chunks = []
    while True:
        try:
            chunk = os.read(master, 65536)
        except OSError:
            break
        if not chunk:
            break
        chunks.append(chunk)
    os.close(master)
    process.wait()
    return b"".join(chunks).decode("utf-8").replace("\r\n", "\n")


def session(commands):
    """[(the line a person types, what the guard printed), ...]"""
    turns = []
    for command in commands:
        assert "'" not in command, command
        typed = "python3 %s check '%s'" % (GUARD, command)
        turns.append((typed, run_in_terminal(["python3", GUARD, "check", command])))
    return turns


def to_html(text):
    """Terminal output as HTML: bold and the two colours the guard uses."""
    out, open_spans = [], 0
    for piece in re.split(r"(\033\[[0-9;]*m)", text):
        code = re.fullmatch(r"\033\[([0-9;]*)m", piece)
        if not code:
            out.append(html.escape(piece))
            continue
        out.append("</span>" * open_spans)
        open_spans = 0
        for value in code.group(1).split(";"):
            if value in ("1", "32", "33"):
                out.append('<span class="sgr%s">' % value)
                open_spans += 1
    return "".join(out) + "</span>" * open_spans


def plain(turns):
    text = "\n\n".join("$ %s\n%s" % (typed, re.sub(r"\033\[[0-9;]*m", "", printed).rstrip("\n"))
                       for typed, printed in turns)
    return text + "\n"


def window(turns):
    body = "\n\n".join('<span class="dim">$</span> %s\n%s'
                       % (html.escape(typed), to_html(printed).rstrip("\n"))
                       for typed, printed in turns)
    return '<pre class="window">%s</pre>' % body


def page(theme, body, size, extra=""):
    colours = THEMES[theme]
    return """<!doctype html>
<meta charset="utf-8">
<style>
  html, body { margin: 0; background: transparent; }
  body { font-family: %(font)s; color: %(text)s; -webkit-font-smoothing: antialiased; }
  .window {
    display: inline-block; margin: 0; padding: 22px 28px;
    font: %(size)dpx/1.55 %(font)s; font-variant-ligatures: none;
    background: %(window)s; border: 1px solid %(border)s; border-radius: 10px;
  }
  .dim { color: %(dim)s; }
  .sgr1 { font-weight: 700; }
  .sgr32 { color: %(32)s; }
  .sgr33 { color: %(33)s; }
  %(extra)s
</style>
%(body)s
""" % dict(colours, font=FONT, size=size, body=body, extra=extra % colours)


def chrome():
    if os.environ.get("CHROME"):
        return shlex.split(os.environ["CHROME"])
    for name in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser",
                 "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if shutil.which(name):
            return [name]
    sys.exit("shots: no Chrome or Chromium found; set CHROME")


def photograph(name, markup, width, height, scale):
    """Render markup in headless Chrome and return the PNG's path."""
    source = os.path.join(BUILD, name + ".html")
    shot = os.path.join(BUILD, name + ".png")
    with open(source, "w", encoding="utf-8") as handle:
        handle.write(markup)
    if os.path.exists(shot):
        os.remove(shot)
    subprocess.run(chrome() + [
        "--headless=new", "--no-first-run", "--disable-gpu", "--hide-scrollbars",
        "--user-data-dir=" + os.path.join(BUILD, "chrome-profile"),
        "--default-background-color=00000000",
        "--force-device-scale-factor=%d" % scale,
        "--window-size=%d,%d" % (width, height),
        "--screenshot=" + shot, "file://" + source,
    ], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    if not os.path.exists(shot):
        sys.exit("shots: Chrome wrote no picture for " + name)
    return shot


def main():
    if not shutil.which("magick"):
        sys.exit("shots: ImageMagick's `magick` is needed")
    os.makedirs(BUILD, exist_ok=True)

    hero = session(HERO)
    sys.stdout.write(plain(hero))
    for theme in THEMES:
        shot = photograph("hero-" + theme, page(theme, window(hero), 15), 1400, 1200, 2)
        # Everything outside the window is transparent: cut the picture to it.
        subprocess.run(["magick", shot, "-trim", "+repage", "-define", "webp:lossless=true",
                        os.path.join(OUT, "hero-%s.webp" % theme)], check=True)

    card = """<div class="card">
  <h1>agent-guardrails</h1>
  <p>%s</p>
  %s
</div>""" % (html.escape(PROMISE), window(session(SOCIAL)))
    layout = """
  html, body { background: %(page)s; }
  .card { box-sizing: border-box; width: 1280px; height: 640px; padding: 0 60px;
          display: flex; flex-direction: column; justify-content: center;
          align-items: flex-start; }
  h1 { margin: 0; font-size: 64px; line-height: 1.1; font-weight: 700; letter-spacing: -1px; }
  p { margin: 22px 0 40px; font-size: 28px; line-height: 1.45; color: %(soft)s; }
"""
    shot = photograph("social", page("dark", card, 24, layout), 1280, 640, 1)
    subprocess.run(["magick", shot, "-background", THEMES["dark"]["page"], "-gravity",
                    "northwest", "-extent", "1280x640", "-alpha", "remove", "-alpha", "off",
                    "-strip", "-define", "png:compression-level=9",
                    os.path.join(OUT, "social.png")], check=True)
    print("\nwrote hero-dark.webp, hero-light.webp and social.png in docs/readme")


if __name__ == "__main__":
    main()
