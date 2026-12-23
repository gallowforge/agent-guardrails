#!/usr/bin/env bash
# Tests .claude/hooks/command-guard.py the way Claude Code uses it: every case
# is a PreToolUse payload on the hook's stdin, and only its stdout and exit
# status are judged.
#
#   1. tests/guard-table.txt, one row per command: flag, pass or known miss.
#   2. The hook protocol: the JSON each mode prints, and the input it ignores.
#
# Usage: tests/test-guard.sh [-v]    (-v also lists every passing case)
set -u

verbose=0
if [ "${1:-}" = "-v" ]; then verbose=1; fi

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
hook="$here/../.claude/hooks/command-guard.py"
table="$here/guard-table.txt"
pass=0
fail=0

ok() {
  pass=$((pass + 1))
  if [ "$verbose" -eq 1 ]; then printf 'ok    %s\n' "$1"; fi
}

not_ok() {
  fail=$((fail + 1))
  printf 'FAIL  %s\n' "$1"
}

json_string() {
  # Print $1 as a JSON string.
  local s=$1
  s=${s//\\/\\\\}
  s=${s//\"/\\\"}
  s=${s//$'\n'/\\n}
  s=${s//$'\t'/\\t}
  printf '"%s"' "$s"
}

payload() {
  # $1 = command, [$2 = cwd], [$3 = tool name]
  printf '{"session_id":"test","hook_event_name":"PreToolUse","cwd":%s,"tool_name":%s,"tool_input":{"command":%s,"description":"test"}}' \
    "$(json_string "${2:-/work/project}")" "$(json_string "${3:-Bash}")" "$(json_string "$1")"
}

run_hook() {
  # stdin = payload, $@ = hook arguments; prints the hook's stdout
  HOME=/home/tester python3 "$hook" "$@"
}

# --- 1. The command table ---------------------------------------------------

rules_re='wants a second look at this command \(([a-z, -]+)\)\.'
rows=0
flag_rows=0
pass_rows=0
miss_rows=0
row_re='^(flag|pass|miss)[[:space:]]+([a-z,-]+)[[:space:]]+(.*)$'

while IFS= read -r line || [ -n "$line" ]; do
  case "$line" in
    '' | '#'*) continue ;;
  esac
  if ! [[ $line =~ $row_re ]]; then
    not_ok "unreadable table row: $line"
    continue
  fi
  verdict=${BASH_REMATCH[1]}
  rules=${BASH_REMATCH[2]}
  shown=${BASH_REMATCH[3]}
  cmd=${shown//␤/$'\n'}
  cmd=${cmd//␉/$'\t'}
  rows=$((rows + 1))
  case "$verdict" in
    flag) flag_rows=$((flag_rows + 1)); want="flag $rules" ;;
    pass) pass_rows=$((pass_rows + 1)); want="pass" ;;
    miss) miss_rows=$((miss_rows + 1)); want="pass" ;;
  esac

  out="$(payload "$cmd" | run_hook ask)"
  status=$?
  if [ "$status" -ne 0 ]; then
    got="exit $status"
  elif [ -z "$out" ]; then
    got="pass"
  elif [[ $out =~ $rules_re ]]; then
    got="flag ${BASH_REMATCH[1]// /}"
  else
    got="unreadable output: $out"
  fi

  if [ "$got" = "$want" ]; then
    ok "$(printf '%-4s  %-24s %s' "$verdict" "$rules" "$shown")"
  else
    not_ok "$(printf '%s\n        wanted: %s\n        got:    %s' "$shown" "$want" "$got")"
  fi
done <"$table"

table_summary="table: $rows rows ($flag_rows flag, $pass_rows pass, $miss_rows known misses)"

# --- 2. The hook protocol ---------------------------------------------------

risky='rm -rf ~/projects/old && git push --force'

shape() {
  # $1 = label, $2 = hook mode argument ("" for none), $3 = python assertions
  # on `h`, the hookSpecificOutput object, and `d`, the whole output.
  local out status
  if [ -n "$2" ]; then
    out="$(payload "$risky" | run_hook "$2")"
  else
    out="$(payload "$risky" | run_hook)"
  fi
  status=$?
  if [ "$status" -eq 0 ] && printf '%s' "$out" | python3 -c "
import json, sys
text = sys.stdin.read()
assert '\n' not in text.strip(), 'one line of JSON'
d = json.loads(text)
assert list(d) == ['hookSpecificOutput'], 'no keys beside hookSpecificOutput'
h = d['hookSpecificOutput']
assert h['hookEventName'] == 'PreToolUse'
allowed = {'hookEventName', 'permissionDecision', 'permissionDecisionReason', 'additionalContext'}
assert set(h) <= allowed, 'only documented fields'
for value in h.values():
    assert isinstance(value, str) and 0 < len(value) < 10000
$3
" 2>/dev/null; then
    ok "$1"
  else
    not_ok "$1: $out"
  fi
}

shape "ask mode asks, with the reasons for the user and for the agent" ask "
assert h['permissionDecision'] == 'ask'
assert '(recursive-delete, force-push)' in h['permissionDecisionReason']
assert '- recursive-delete: \`rm -rf ~/projects/old\`' in h['permissionDecisionReason']
assert '- force-push: \`git push --force\`' in h['permissionDecisionReason']
assert h['additionalContext'].startswith('agent-guardrails held this command')
"
shape "warn mode adds context and makes no permission decision" warn "
assert 'permissionDecision' not in h and 'permissionDecisionReason' not in h
assert h['additionalContext'].startswith('agent-guardrails note, nothing was stopped')
assert '(recursive-delete, force-push)' in h['additionalContext']
"
shape "deny mode denies and says the command was not run" deny "
assert h['permissionDecision'] == 'deny'
assert h['permissionDecisionReason'].startswith('agent-guardrails blocked this command')
assert 'It was not run.' in h['permissionDecisionReason']
assert 'additionalContext' not in h
"
shape "no mode argument means ask" "" "assert h['permissionDecision'] == 'ask'"
shape "an unknown mode argument means ask" loud "assert h['permissionDecision'] == 'ask'"

silent() {
  # $1 = label, $2 = raw stdin for the hook; expects exit 0 and no output
  local out status
  out="$(printf '%s' "$2" | run_hook ask 2>&1)"
  status=$?
  if [ "$status" -eq 0 ] && [ -z "$out" ]; then
    ok "$1"
  else
    not_ok "$1: exit $status, output: $out"
  fi
}

silent "a safe command prints nothing" "$(payload 'npm test')"
silent "another tool is ignored" "$(payload 'rm -rf /' /work/project Write)"
silent "input that is not JSON is ignored" 'not json'
silent "empty input is ignored" ''
silent "a JSON array is ignored" '[1, 2]'
silent "a JSON string is ignored" '"rm -rf /"'
silent "JSON null is ignored" 'null'
silent "a payload with no tool_input is ignored" '{"tool_name":"Bash"}'
silent "a command that is not a string is ignored" '{"tool_name":"Bash","tool_input":{"command":["rm","-rf","/"]}}'
silent "an empty command is ignored" "$(payload '   ')"

# Text nested too deeply to read must not crash the hook or stall the session:
# it exits 0 with a note for the user, and Claude Code's own permission flow
# decides.
# shellcheck disable=SC2016  # the $( below is Python text, not shell
deep="$(payload "$(python3 -c 'print("echo " + "$(" * 5000 + "rm -rf /" + ")" * 5000)')" | run_hook ask 2>&1)"
status=$?
if [ "$status" -eq 0 ] && printf '%s' "$deep" | python3 -c '
import json, sys
reply = json.load(sys.stdin)
assert list(reply) == ["systemMessage"], reply
assert reply["systemMessage"].startswith("agent-guardrails could not read this command")
'; then
  ok "5,000 nested substitutions: exit 0 and a note, no crash"
else
  not_ok "5,000 nested substitutions: exit $status, output: ${deep:0:300}"
fi

expect_flag() {
  # $1 = label, $2 = want (pass|flag), $3 = command, $4 = cwd, [$5 = HOME]
  local out got
  out="$(payload "$3" "$4" | HOME="${5:-/home/tester}" python3 "$hook" ask)"
  if [ -z "$out" ]; then got=pass; else got=flag; fi
  if [ "$got" = "$2" ]; then ok "$1"; else not_ok "$1: wanted $2, got $got"; fi
}

expect_flag "the payload's cwd is the project: its own subtree passes" \
  pass 'rm -rf /srv/app/build' /srv/app
expect_flag "the payload's cwd is the project: the same path from elsewhere is held" \
  flag 'rm -rf /srv/app/build' /srv/other
expect_flag "a session started in the home directory has no project to stay inside" \
  flag 'rm -rf Documents' /home/tester
expect_flag "a session started in / has no project to stay inside" \
  flag 'rm -rf etc' /
expect_flag "~ is read with the HOME of the user running the hook" \
  pass 'rm -rf ~/app/build' /home/sam/app /home/sam
expect_flag "a home directory under /tmp is still a home directory" \
  flag 'rm -rf ~/' /tmp/sam/app /tmp/sam
expect_flag "and the scratch space beside it is still scratch" \
  pass 'rm -rf /tmp/build-cache' /tmp/sam/app /tmp/sam

long_command="$(printf 'echo %05000d; ' 0 1 2 3 4 5 6 7 8 9)rm -rf /srv/data"
expect_flag "a 50,000 character command is still read to the end" \
  flag "$long_command" /work/project

check_cli() {
  # $1 = label, $2 = expected exit status, $3 = expected first line, $4.. = arguments
  local label=$1 want_status=$2 want_line=$3 out status
  shift 3
  out="$(HOME=/home/tester python3 "$hook" "$@" 2>&1)"
  status=$?
  if [ "$status" -eq "$want_status" ] && [ "$(printf '%s\n' "$out" | head -n 1)" = "$want_line" ]; then
    ok "$label"
  else
    not_ok "$label: exit $status, output: $out"
  fi
}

check_cli "check: a held command exits 1 and names the rule" 1 \
  "HOLD  1 rule matched: force-push" check --cwd /work/project 'git push -f'
check_cli "check: a clean command exits 0" 0 \
  "PASS  no rule matched" check --cwd /work/project 'git push'
check_cli "check: no command is a usage error" 2 \
  "usage: command-guard.py check [--cwd DIR] COMMAND" check
check_cli "rules: lists the rules, recursive-delete first" 0 \
  "recursive-delete  rm -r, find -delete: outside the project, all of it, or a variable" rules

rule_count="$(python3 "$hook" rules | grep -c '^[a-z]')"
if [ "$rule_count" -eq 8 ]; then ok "rules: eight rules"; else not_ok "rules: expected 8, got $rule_count"; fi

echo "$table_summary"
echo "guard: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
