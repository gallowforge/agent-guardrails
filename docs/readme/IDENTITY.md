# agent-guardrails: how the README looks

**The idea.** This is a tool with no screen. What it has to show is what it
prints, so the README is made of real terminal output: one picture at the
top, and every other session as a `console` block a reader can select and a
search engine can read.

## README images

- There is one image, the hero: the command guard run on three commands,
  holding two and passing one, with the rule and the reason for each hold.
- It is a straight capture. `docs/readme/src/shots.py` runs each command for
  real in a pseudo-terminal, lays the output out as a flat terminal window
  and has a headless Chrome photograph it at twice the size it is shown. No
  perspective, no glow, no shadow, no background, and no text that the tool
  did not print.
- The window has a one-pixel border in GitHub's border colour (`#30363d`
  dark, `#d0d7de` light) and corners rounded by 10 CSS pixels. Everything
  outside it is transparent, so it sits on GitHub's page in either theme.
- It ships dark and light, switched with `<picture>` and
  `prefers-color-scheme`. Lossless WebP, 840 CSS pixels wide in the README,
  where its text is about 14 pixels high.
- `docs/readme/social.png` (1280x640) is the link preview: the name, the
  one-sentence promise and one real session on a flat `#0d1117` ground.
- `make shots` rebuilds all three. It needs Chrome or Chromium and
  ImageMagick. The whole folder stays under 3 MB.

**Type.** One monospace face for everything: JetBrains Mono, falling back to
the system's own monospace font.

**Colour.** GitHub's own palette, because that is the page the picture sits
on. Text `#e6edf3` on `#0d1117` in the dark version, `#1f2328` on `#ffffff`
in the light one. The only colours are the two the guard prints to a
terminal: amber for a hold (`#d29922` dark, `#9a6700` light) and green for a
pass (`#3fb950` dark, `#1a7f37` light).

**Truth.** `tests/test-readme.py`, part of `make verify`, runs every guard
session shown in the README again and compares the output character for
character, and checks every count in "How it is tested" against what the
suites printed.
