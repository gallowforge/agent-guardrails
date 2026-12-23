#!/usr/bin/env bash
# Checks bin/claude-sessions against transcript directories built here: the
# order, the three sources of a title, the filter, and where it looks.
# Nothing outside a temporary directory is read.
#
# Usage: tests/test-sessions.sh [-v]    (-v also lists every passing case)
set -u

verbose=0
if [ "${1:-}" = "-v" ]; then verbose=1; fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tool="$here/../bin/claude-sessions"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
pass=0
fail=0

A=11111111-1111-4111-8111-111111111111
B=22222222-2222-4222-8222-222222222222
C=33333333-3333-4333-8333-333333333333
D=44444444-4444-4444-8444-444444444444
E=55555555-5555-4555-8555-555555555555

# Five sessions of an invented project, last used 5 minutes to 9 days ago.
python3 - "$work/sessions" "$A" "$B" "$C" "$D" "$E" <<'EOF'
import json, os, sys, time

root, a, b, c, d, e = sys.argv[1:]
os.makedirs(root)
now = time.time()


def session(name, minutes_ago, records, raw=""):
    path = os.path.join(root, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(raw)
        for record in records:
            handle.write(json.dumps(record) + "\n")
    os.utime(path, (now - minutes_ago * 60, now - minutes_ago * 60))


def user(text, **extra):
    return dict({"type": "user", "message": {"role": "user", "content": text}}, **extra)


session(a + ".jsonl", 5, [
    user("why does the orders endpoint time out"),
    {"type": "ai-title", "aiTitle": "Investigate orders timeout"},
    {"type": "ai-title", "aiTitle": "Paginate the orders API"},
])
session(b + ".jsonl", 3 * 60, [
    {"type": "ai-title", "aiTitle": "Refactor billing module"},
    {"type": "custom-title", "customTitle": "Billing: split the invoice job"},
    {"type": "ai-title", "aiTitle": "A later generated title"},
])
session(c + ".jsonl", 26 * 60, [
    user("<command-name>/clear</command-name>"),
    user("a note Claude Code wrote", isMeta=True),
    user([{"type": "image"}, {"type": "text", "text": "Add   a retry\nto the webhook sender"}]),
    {"type": "assistant", "message": {"content": [{"type": "text", "text": "ok"}]}},
], raw="this line is not JSON\n[1, 2, 3]\n")
session(d + ".jsonl", 9 * 24 * 60, [])
session(e + ".jsonl", 2 * 24 * 60, [
    user("x" * 80),
])
# Files Claude Code keeps beside the transcripts, none of which is a session.
session(a + ".orphaned-1767225600000-abc.jsonl", 1, [user("orphaned copy")])
session(b + ".jsonl.superseded-1767225600000", 1, [user("superseded copy")])
session("notes.jsonl", 1, [user("not a session id")])
os.makedirs(os.path.join(root, a, "subagents"))
os.makedirs(os.path.join(root, "memory"))
EOF

run() {
  CLAUDE_SESSIONS_DIR="$work/sessions" python3 "$tool" "$@" 2>&1
}

check() {
  # $1 = label, $2 = expected text, $3 = actual text
  if [ "$3" = "$2" ]; then
    pass=$((pass + 1))
    if [ "$verbose" -eq 1 ]; then printf 'ok    %s\n' "$1"; fi
  else
    fail=$((fail + 1))
    printf 'FAIL  %s\n        wanted: %s\n        got:    %s\n' "$1" "$2" "$3"
  fi
}

row() {
  # The row for session id $2 in output $1, with runs of spaces squeezed.
  printf '%s\n' "$1" | grep -- "$2" | tr -s ' '
}

all="$(run)"
check "five sessions and a header, nothing else" "6" "$(printf '%s\n' "$all" | wc -l | tr -d ' ')"
check "the header names the columns" "LAST USED SIZE TITLE RESUME WITH" \
  "$(printf '%s\n' "$all" | head -n 1 | tr -s ' ' | sed 's/ $//')"
check "newest first" "$A $B $C $E $D" \
  "$(printf '%s\n' "$all" | sed -n 's/.*claude --resume //p' | tr '\n' ' ' | sed 's/ $//')"
check "the last generated title wins over earlier ones" \
  " 5m ago 0K Paginate the orders API claude --resume $A" "$(row "$all" "$A")"
check "a title you set wins over generated ones" \
  " 3h ago 0K Billing: split the invoice job claude --resume $B" "$(row "$all" "$B")"
check "no title: the first prompt, on one line; commands and notes skipped" \
  " 1d ago 0K Add a retry to the webhook sender claude --resume $C" "$(row "$all" "$C")"
check "an empty transcript still gets a row" \
  " 9d ago 0K (no title) claude --resume $D" "$(row "$all" "$D")"
check "a long title is cut at 58 characters" \
  " 2d ago 0K $(printf 'x%.0s' $(seq 58)) claude --resume $E" "$(row "$all" "$E")"

check "-n 2 keeps the two most recent" "$A $B" \
  "$(run -n 2 | sed -n 's/.*claude --resume //p' | tr '\n' ' ' | sed 's/ $//')"
check "a filter matches titles, ignoring case" "$B" \
  "$(run BILLING | sed -n 's/.*claude --resume //p')"
check "-n and a filter together" "$A" \
  "$(run -n 1 the | sed -n 's/.*claude --resume //p')"
check "no match says so" "no matching sessions" "$(run nothing-has-this-title)"

run -n >/dev/null
check "-n without a number: exit 2" "2" "$?"
check "-n with a word: the usage line" "usage: claude-sessions [-n COUNT] [FILTER]" "$(run -n many)"
run -n 0 >/dev/null
check "-n 0: exit 2" "2" "$?"
check "--help starts with what the tool does" \
  "List the saved Claude Code sessions of this directory, newest first." \
  "$(run --help | head -n 1)"

# Where it looks when CLAUDE_SESSIONS_DIR is not set.
mkdir -p "$work/home" "$work/config" "$work/My Project.v2"
project="$(cd "$work/My Project.v2" && pwd -P)"
slug="$(printf '%s' "$project" | sed 's/[^A-Za-z0-9]/-/g')"

mkdir -p "$work/config/projects/$slug"
cp "$work/sessions/$A.jsonl" "$work/config/projects/$slug/"
check "CLAUDE_CONFIG_DIR/projects/<path with - for every other character>" "$A" \
  "$(cd "$project" && env -u CLAUDE_SESSIONS_DIR HOME="$work/home" CLAUDE_CONFIG_DIR="$work/config" \
    python3 "$tool" | sed -n 's/.*claude --resume //p')"

mkdir -p "$work/home/.claude/projects/$slug"
cp "$work/sessions/$B.jsonl" "$work/home/.claude/projects/$slug/"
check "the .claude folder of HOME when CLAUDE_CONFIG_DIR is not set" "$B" \
  "$(cd "$project" && env -u CLAUDE_SESSIONS_DIR -u CLAUDE_CONFIG_DIR HOME="$work/home" \
    python3 "$tool" | sed -n 's/.*claude --resume //p')"

out="$(cd "$work" && env -u CLAUDE_SESSIONS_DIR -u CLAUDE_CONFIG_DIR HOME="$work/home" python3 "$tool" 2>&1)"
status=$?
check "a directory with no sessions: exit 1" "1" "$status"
check "and it says where it looked" "claude-sessions: no saved sessions for this directory" \
  "$(printf '%s\n' "$out" | head -n 1)"

echo "sessions: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
