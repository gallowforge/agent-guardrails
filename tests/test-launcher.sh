#!/usr/bin/env bash
# Checks when bin/claude adds --dangerously-skip-permissions. A stub stands in
# for the real claude and prints the arguments and PATH it was given.
# Terminal cases run on a pseudo-terminal opened with Python's pty module.
#
# The launcher is POSIX sh, so every case runs once per shell in
# LAUNCHER_SHELLS (default: "sh bash"; add dash, "busybox sh", ksh ...).
#
# Usage: tests/test-launcher.sh [-v]    (-v also lists every passing case)
set -u

verbose=0
if [ "${1:-}" = "-v" ]; then verbose=1; fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
launcher_dir="$(cd "$here/../bin" && pwd)"
launcher="$launcher_dir/claude"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

mkdir -p "$work/real" "$work/tools" "$work/root"
cat >"$work/real/claude" <<'EOF'
#!/bin/sh
printf 'ARGS:'
for arg in "$@"; do printf '[%s]' "$arg"; done
printf '\n'
printf 'PATH:%s\n' "$PATH"
exit "${STUB_EXIT:-0}"
EOF
printf '#!/bin/sh\necho 0\n' >"$work/root/id"
chmod +x "$work/real/claude" "$work/root/id"
ln -s "$launcher_dir" "$work/link"
# A PATH with what the launcher itself calls and no claude anywhere on it.
ln -s "$(command -v dirname)" "$(command -v id)" "$work/tools/"

base_path="$launcher_dir:$work/real:$PATH"
flag='[--dangerously-skip-permissions]'
pass=0
fail=0
shell_cmd=()
shell_name=""

in_tty() {
  # Run "$@" with stdin, stdout and stderr on a fresh pseudo-terminal.
  python3 -c 'import pty, sys; sys.exit(pty.spawn(sys.argv[1:]) >> 8)' "$@" </dev/null | tr -d '\r'
}

args_of() {
  # The stub's ARGS line, without the prefix.
  printf '%s\n' "$1" | sed -n 's/^ARGS://p' | head -n 1
}

expect() {
  # $1 = label, $2 = expected arguments as the stub prints them, $3 = output
  local got
  got="$(args_of "$3")"
  if [ "$got" = "$2" ]; then
    pass=$((pass + 1))
    if [ "$verbose" -eq 1 ]; then printf 'ok    %-8s %-46s %s\n' "$shell_name" "$1" "$got"; fi
  else
    fail=$((fail + 1))
    printf 'FAIL  %s: %s\n        wanted: %s\n        got:    %s\n' "$shell_name" "$1" "$2" "$3"
  fi
}

claude() {
  # The launcher under the shell being tested, by path as PATH would find it.
  PATH="$base_path" "${shell_cmd[@]}" "$launcher" "$@"
}

tty_claude() {
  in_tty env PATH="$base_path" "${shell_cmd[@]}" "$launcher" "$@"
}

for shell_name in ${LAUNCHER_SHELLS:-sh bash}; do
  case "$shell_name" in
    busybox) shell_cmd=(busybox sh) ;;
    *) shell_cmd=("$shell_name") ;;
  esac
  if ! command -v "${shell_cmd[0]}" >/dev/null 2>&1; then
    fail=$((fail + 1))
    echo "FAIL  $shell_name: shell not found"
    continue
  fi
  shell_cmd[0]="$(command -v "${shell_cmd[0]}")"

  # No terminal: nothing is added.
  expect "script: no flag" "[fix][the][test]" "$(claude fix the test </dev/null)"
  expect "script, no arguments: no flag" "" "$(claude </dev/null)"
  expect "script, print mode: no flag" "[-p][hi there]" "$(claude -p 'hi there' </dev/null)"

  # A person at the terminal: the flag goes first, the rest is untouched.
  expect "terminal, no arguments: flag" "$flag" "$(tty_claude)"
  expect "terminal, a prompt: flag" "${flag}[fix the failing test]" \
    "$(tty_claude 'fix the failing test')"
  expect "terminal, options then prompt: flag" "${flag}[--model][opus][fix the test]" \
    "$(tty_claude --model opus 'fix the test')"
  expect "terminal, --continue: flag" "${flag}[--continue]" "$(tty_claude --continue)"
  expect "terminal, -r with an id: flag" "${flag}[-r][abc123]" "$(tty_claude -r abc123)"
  expect "arguments arrive exactly as typed" "${flag}[--append-system-prompt][a  b][*][\$HOME]['q']" \
    "$(tty_claude --append-system-prompt 'a  b' '*' "\$HOME" "'q'")"

  # Print mode and sessions that do not run in this terminal.
  expect "terminal, -p: no flag" "[-p][hi]" "$(tty_claude -p hi)"
  expect "terminal, --print: no flag" "[--print][hi]" "$(tty_claude --print hi)"
  expect "terminal, -cp bundled: no flag" "[-cp][hi]" "$(tty_claude -cp hi)"
  expect "terminal, --bg: no flag" "[--bg][run the tests]" "$(tty_claude --bg 'run the tests')"
  expect "terminal, --cloud: no flag" "[--cloud][run the tests]" "$(tty_claude --cloud 'run the tests')"

  # The caller's own permission choice wins.
  expect "--permission-mode plan: no flag" "[--permission-mode][plan]" \
    "$(tty_claude --permission-mode plan)"
  expect "--permission-mode=manual: no flag" "[--permission-mode=manual]" \
    "$(tty_claude --permission-mode=manual)"
  expect "flag already given: not doubled" "${flag}[hi there]" \
    "$(tty_claude --dangerously-skip-permissions 'hi there')"
  expect "--allow-dangerously-skip-permissions: no flag" "[--allow-dangerously-skip-permissions]" \
    "$(tty_claude --allow-dangerously-skip-permissions)"
  expect "--restricted: no flag" "[--restricted]" "$(tty_claude --restricted)"
  expect "CLAUDE_CODE_RESTRICTED set: no flag" "[fix the test]" \
    "$(in_tty env PATH="$base_path" CLAUDE_CODE_RESTRICTED=1 "${shell_cmd[@]}" "$launcher" 'fix the test')"
  expect "root: no flag" "[fix the test]" \
    "$(in_tty env PATH="$launcher_dir:$work/root:$work/real:$PATH" "${shell_cmd[@]}" "$launcher" 'fix the test')"

  # Subcommands, and anything that looks like one.
  expect "subcommand mcp: no flag" "[mcp][list]" "$(tty_claude mcp list)"
  expect "subcommand attach: no flag" "[attach][abc123]" "$(tty_claude attach abc123)"
  expect "subcommand auto-mode: no flag" "[auto-mode]" "$(tty_claude auto-mode)"
  expect "a subcommand this launcher has never heard of: no flag" "[frobnicate][now]" \
    "$(tty_claude frobnicate now)"
  expect "a one-word prompt looks like a subcommand: no flag" "[hello]" "$(tty_claude hello)"
  expect "a capitalised word is a prompt: flag" "${flag}[Hello]" "$(tty_claude Hello)"

  # One end of the session is a pipe.
  expect "terminal in, pipe out: no flag" "[fix the test]" \
    "$(in_tty env PATH="$base_path" sh -c '"$@" | cat' _ "${shell_cmd[@]}" "$launcher" 'fix the test')"
  expect "pipe in, terminal out: no flag" "[fix the test]" \
    "$(in_tty env PATH="$base_path" sh -c 'echo | "$@"' _ "${shell_cmd[@]}" "$launcher" 'fix the test')"

  # Finding the real claude.
  out="$(tty_claude)"
  case "$(printf '%s\n' "$out" | sed -n 's/^PATH://p')" in
    "$work/real:$PATH") expect "the real claude runs with the launcher off PATH" "$flag" "$out" ;;
    *) expect "the real claude runs with the launcher off PATH" "PATH without $launcher_dir" "$out" ;;
  esac
  expect "launcher directory listed twice, and through a symlink" "$flag" \
    "$(in_tty env PATH="$launcher_dir:$work/link:$launcher_dir/:$work/real:$PATH" "${shell_cmd[@]}" "$launcher")"
  expect "reached through a symlinked directory" "$flag" \
    "$(in_tty env PATH="$work/link:$work/real:$PATH" "${shell_cmd[@]}" "$work/link/claude")"
  expect "an empty PATH entry is kept, not skipped over" "$flag" \
    "$(in_tty env PATH="$launcher_dir::$work/real:$PATH" "${shell_cmd[@]}" "$launcher")"

  out="$(PATH="$launcher_dir:$work/tools" "${shell_cmd[@]}" "$launcher" hello 2>&1 </dev/null)"
  status=$?
  if [ "$status" -eq 127 ] && [ "$out" = "claude launcher: no other claude on PATH; install Claude Code first" ]; then
    expect "no real claude: exit 127 with a message" "" ""
  else
    expect "no real claude: exit 127 with a message" "exit 127" "exit $status: $out"
  fi

  STUB_EXIT=7 claude -p hi </dev/null >/dev/null
  status=$?
  if [ "$status" -eq 7 ]; then
    expect "the real claude's exit status comes back" "" ""
  else
    expect "the real claude's exit status comes back" "exit 7" "exit $status"
  fi
done

echo "launcher: $pass passed, $fail failed (shells: ${LAUNCHER_SHELLS:-sh bash}; sh is $(readlink "$(command -v sh)" 2>/dev/null || echo sh))"
[ "$fail" -eq 0 ]
