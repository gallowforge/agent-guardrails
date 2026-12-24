#!/usr/bin/env python3
"""Mutation testing of the command guard: change .claude/hooks/command-guard.py
one small step at a time and see whether the suites notice.

    tests/mutation.py [--workers N] [--min-score PERCENT] [--confirm] [--resume]
    tests/mutation.py --part K/N    a share of the changes, for one of N machines
    tests/mutation.py --merge FOLDER [--min-score PERCENT]    the shares, together
    tests/mutation.py check    what one changed hook has to get past
    tests/mutation.py table    the first of those checks

`make mutation` builds a virtualenv with Cosmic Ray under .mutation/ and runs
this file with it. The working tree is never changed: each worker gets its own
copy of the hook and the tests under .mutation/work/, and Cosmic Ray edits
that. The result is printed, and every change the suites let through is
written to .mutation/report.txt with its diff. docs/mutation-testing.md has
the numbers and the reason for each one that is left.

--confirm also runs the whole of tests/test-guard.sh, which starts the hook
once for every row of the table, against each changed hook that got past
everything else. --resume carries on a run that was stopped.

--part K/N tests every Nth change, starting with the Kth, and writes the
outcomes to .mutation/part-K.json; --merge FOLDER puts the parts in a folder
together into one report. .github/workflows/mutation.yml uses the two to share
the run among several machines.
"""
import glob
import io
import json
import multiprocessing
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

KIT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
HOOK = os.path.join(".claude", "hooks", "command-guard.py")
CONFIG = os.path.join("tests", "mutation.toml")
OUT = os.path.join(KIT, ".mutation")

# What a changed hook has to get past, cheapest first: (name, command, the
# longest it may take when the run has not measured its own limit, what the
# report calls it, the line it prints when nothing failed). Each runs in the
# worker's copy. The line is asked for as well as exit status 0, because a
# changed hook can end the suite that loads it before a single case has run.
STAGES = (
    ("table", ["python3", "tests/mutation.py", "table"], 30,
     "the command table", r"^table: \d+ rows, 0 failed$"),
    ("properties", ["python3", "tests/test-guard-properties.py"], 60,
     "the properties", r"^properties: \d+ passed, 0 failed$"),
    ("protocol", ["bash", "tests/test-guard.sh", "protocol"], 60,
     "the protocol checks", r"^guard: \d+ passed, 0 failed$"),
)
CONFIRM = ("guard", ["bash", "tests/test-guard.sh"], 300,
           "the table again, one hook process per row", r"^guard: \d+ passed, 0 failed$")
MEMORY = 2 << 30  # bytes one test process may map: a changed loop can grow without end


def stages():
    return STAGES + ((CONFIRM,) if os.environ.get("MUTATION_CONFIRM") else ())


# --------------------------------------------------------------------------
# What one changed hook has to get past
# --------------------------------------------------------------------------

def check_table():
    """tests/guard-table.txt through the hook, in this one process.

    It asks what the first part of tests/test-guard.sh asks: every row goes
    to the hook's own entry point as a PreToolUse payload on stdin, in ask
    mode, with the project at /work/project and HOME=/home/tester, and the
    answer is read from what the hook prints. The difference is that the
    shell suite starts Python once per row. Here the hook's source is compiled
    once and run afresh for every row, so no row can see what another left
    behind.
    """
    os.environ["HOME"] = "/home/tester"
    with open(HOOK, encoding="utf-8") as handle:
        code = compile(handle.read(), HOOK, "exec")
    held = re.compile(r"wants a second look at this command \(([a-z, -]+)\)\.")
    stdin, stdout = sys.stdin, sys.stdout
    rows = 0
    with open(os.path.join("tests", "guard-table.txt"), encoding="utf-8") as handle:
        for line in handle:
            line = line.rstrip("\n")
            if not line or line.startswith("#"):
                continue
            row = re.match(r"(flag|pass|miss)\s+([a-z,-]+)\s+(.*)$", line)
            if not row:
                return 1
            verdict, rules, command = row.groups()
            command = command.replace("\u2424", "\n").replace("\u2409", "\t")
            payload = {"session_id": "test", "hook_event_name": "PreToolUse",
                       "cwd": "/work/project", "tool_name": "Bash",
                       "tool_input": {"command": command, "description": "test"}}
            hook = {"__name__": "command_guard"}
            sys.stdin, sys.stdout = io.StringIO(json.dumps(payload)), io.StringIO()
            try:
                exec(code, hook)
                status = hook["main"](["ask"])
                printed = sys.stdout.getvalue()
            except (Exception, SystemExit):
                return 1
            finally:
                sys.stdin, sys.stdout = stdin, stdout
            if status != 0:
                return 1
            answer = held.search(printed)
            if not printed:
                got = "pass"
            elif answer:
                got = "flag " + answer.group(1).replace(" ", "")
            else:
                return 1
            if got != ("flag " + rules if verdict == "flag" else "pass"):
                return 1
            rows += 1
    print("table: %d rows, 0 failed" % rows)
    return 0


def _limit_memory():
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except (ImportError, ValueError, OSError):
        pass


def stage(command, limit, proof, cwd=None):
    """Run one suite: "passed", "failed" or "timeout".

    The first FAIL line settles it, so the rest of the suite is not waited for.
    """
    proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True, preexec_fn=_limit_memory)
    late = threading.Event()

    def stop():
        try:  # the suite and every hook it started
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()

    def out_of_time():
        late.set()
        stop()

    clock = threading.Timer(limit, out_of_time)
    clock.start()
    failed = said_so = False
    try:
        for line in proc.stdout:
            line = line.decode("utf-8", "replace").rstrip("\n")
            if line.startswith("FAIL"):
                failed = True
                stop()
                break
            said_so = said_so or bool(re.match(proof, line))
        proc.wait()
    finally:
        clock.cancel()
        proc.stdout.close()
    if failed:
        return "failed"
    if late.is_set():
        return "timeout"
    return "passed" if proc.returncode == 0 and said_so else "failed"


def check():
    """Exit 0 when every suite passes, which for a changed hook means it survived."""
    limits = [float(n) for n in os.environ.get("MUTATION_LIMITS", "").split(",") if n]
    for index, (name, command, default, _, proof) in enumerate(stages()):
        verdict = stage(command, limits[index] if index < len(limits) else default, proof)
        if verdict != "passed":
            print("%s: %s" % (name, verdict))
            return 1
    print("every suite passed")
    return 0


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------

def copy_of_the_kit(number):
    """A copy of the hook and the tests for one worker to change."""
    target = os.path.join(OUT, "work", str(number))
    if os.path.isdir(target):
        shutil.rmtree(target)
    os.makedirs(os.path.join(target, os.path.dirname(HOOK)))
    shutil.copy2(os.path.join(KIT, HOOK), os.path.join(target, HOOK))
    shutil.copytree(os.path.join(KIT, "tests"), os.path.join(target, "tests"),
                    ignore=shutil.ignore_patterns("__pycache__"))
    return target


def measure(copy):
    """Run the suites on the unchanged hook and set each one's time limit."""
    limits = []
    for name, command, default, _, proof in stages():
        started = time.time()
        if stage(command, default, proof, cwd=copy) != "passed":
            sys.exit("mutation: `%s` fails on the unchanged hook; fix that first"
                     % " ".join(command))
        took = time.time() - started
        # The workers share the machine, so a suite gets three times its own
        # time plus five seconds before a changed hook counts as hung.
        limits.append(round(min(default, 3 * took + 5), 1))
        print("  %-10s %5.1f s unchanged, limit %5.1f s" % (name, took, limits[-1]))
    return limits


def _take_a_copy(copies):
    os.chdir(copies.get())


def _test(job):
    from cosmic_ray.mutating import mutate_and_test
    item, command, timeout = job
    return item.job_id, mutate_and_test(item.mutations, command, timeout)


def sections():
    """The numbered parts of the hook: [(first line, title)]."""
    found = [(1, "Before part 1: the rule list and the limits")]
    with open(os.path.join(KIT, HOOK), encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if re.match(r"# \d+\. ", line):
                found.append((number, line[2:].strip()))
    return found


def report(db, version, min_score):
    from cosmic_ray.work_item import TestOutcome
    parts = sections()
    rows = {title: [0, 0, 0, 0] for _, title in parts}  # mutants, killed, timeout, survived
    caught_by = {stage[0]: 0 for stage in STAGES + (CONFIRM,)}
    survivors, broken = [], []
    with open(os.path.join(KIT, HOOK), encoding="utf-8") as handle:
        source = handle.read().split("\n")
    for item, result in db.completed_work_items:
        mutation = item.mutations[0]
        line = mutation.start_pos[0]
        title = [name for first, name in parts if first <= line][-1]
        row = rows[title]
        row[0] += 1
        said = (result.output or "").strip()
        suite, _, verdict = said.partition(": ")
        if result.test_outcome == TestOutcome.SURVIVED:
            row[3] += 1
            survivors.append((line, mutation.operator_name, mutation.occurrence, result.diff))
        elif result.test_outcome == TestOutcome.KILLED and suite in caught_by:
            row[2 if verdict == "timeout" else 1] += 1
            caught_by[suite] += 1
        elif result.test_outcome == TestOutcome.KILLED and said == "timeout":
            row[2] += 1
        else:
            broken.append((line, mutation.operator_name, said[-300:]))
    pending = db.num_work_items - db.num_results

    def score(row):
        return "%5.1f%%" % (100.0 * (row[1] + row[2]) / row[0]) if row[0] else "     -"

    total = [sum(row[n] for row in rows.values()) for n in range(4)]
    print("\nMutation testing of %s with Cosmic Ray %s\n" % (HOOK, version))
    print("%-46s %7s %7s %7s %8s %6s" % ("part of the hook", "mutants", "killed",
                                         "timeout", "survived", "score"))
    for _, title in parts:
        print("%-46s %7d %7d %7d %8d %s" % ((title[:46],) + tuple(rows[title])
                                            + (score(rows[title]),)))
    print("%-46s %7d %7d %7d %8d %s" % (("all of it",) + tuple(total) + (score(total),)))
    print("\ncaught by: " + ", ".join(
        "%s %d" % (label, caught_by[name]) for name, _, _, label, _ in stages()))

    survivors.sort()
    path = os.path.join(OUT, "report.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("%d mutants, %d killed, %d timed out, %d survived: %s\n"
                     % (tuple(total) + (score(total).strip(),)))
        for line, operator, occurrence, diff in survivors:
            handle.write("\n%s\nline %d  %s  occurrence %d\n    %s\n\n%s\n" % (
                "-" * 76, line, operator.replace("core/", ""), occurrence,
                source[line - 1].strip(), diff or ""))
    print("survivors with their diffs: " + os.path.relpath(path))

    if broken or pending:
        for line, operator, said in broken[:10]:
            print("could not be tested: line %d %s: %s" % (line, operator, said))
        sys.exit("mutation: %d mutants could not be tested and %d were not reached"
                 % (len(broken), pending))
    reached = 100.0 * (total[1] + total[2]) / total[0]
    if reached < min_score:
        sys.exit("mutation: the score %.1f%% is under the %.1f%% this repository holds"
                 % (reached, min_score))


def cosmic_ray():
    try:
        from importlib.metadata import version
        import cosmic_ray.config
        import cosmic_ray.work_db
    except ImportError:
        sys.exit("mutation: this Python has no Cosmic Ray; `make mutation` sets one up")
    return cosmic_ray, version("cosmic_ray")


def new_session(session, cwd):
    subprocess.run([sys.executable, "-m", "cosmic_ray.cli", "init", "--force", CONFIG, session],
                   cwd=cwd, check=True)


def name_of(item):
    """What a change is called on every machine. Its id is new in every session."""
    return "%s %d" % (item.mutations[0].operator_name, item.mutations[0].occurrence)


def run(workers, min_score, resume, part):
    cr, version = cosmic_ray()
    session = os.path.join(OUT, "session.sqlite")
    copies = [copy_of_the_kit(number) for number in range(1, workers + 1)]
    config = cr.config.load_config(os.path.join(KIT, CONFIG))
    if not (resume and os.path.exists(session)):
        new_session(session, copies[0])

    print("mutation: the suites on the unchanged hook")
    os.environ["MUTATION_LIMITS"] = ",".join(str(limit) for limit in measure(copies[0]))

    with cr.work_db.use_db(session, cr.work_db.WorkDB.Mode.open) as db:
        number, parts = part
        mine = sorted((name_of(item), item.job_id) for item in db.work_items)[number - 1::parts]
        names = {job_id: name for name, job_id in mine}
        todo = [(item, config.test_command, config.timeout)
                for item in db.pending_work_items if item.job_id in names]
        count = len(mine)
        done = count - len(todo)
        print("mutation: %d mutants, %d to test, %d workers" % (count, len(todo), workers))
        context = multiprocessing.get_context("spawn")
        queue = context.Queue()
        for copy in copies:
            queue.put(copy)
        started = time.time()
        with context.Pool(workers, _take_a_copy, (queue,)) as pool:
            for job_id, result in pool.imap_unordered(_test, todo):
                db.set_result(job_id, result)
                done += 1
                if done % 250 == 0 or done == count:
                    print("  %5d of %d   %3.0f min" % (done, count, (time.time() - started) / 60),
                          flush=True)
        if parts == 1:
            return report(db, version, min_score)
        outcomes = {names[job_id]: [result.worker_outcome.value, result.output,
                                    result.test_outcome and result.test_outcome.value, result.diff]
                    for job_id, result in db.results if job_id in names}
        path = os.path.join(OUT, "part-%d.json" % number)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(outcomes, handle)
        print("part %d of %d: %s" % (number, parts, os.path.relpath(path)))


def merge(folder, min_score):
    cr, version = cosmic_ray()
    from cosmic_ray.work_item import TestOutcome, WorkerOutcome, WorkResult
    outcomes = {}
    for path in sorted(glob.glob(os.path.join(folder, "**", "part-*.json"), recursive=True)):
        with open(path, encoding="utf-8") as handle:
            outcomes.update(json.load(handle))
    if not outcomes:
        sys.exit("mutation: no part-*.json under " + folder)
    os.makedirs(OUT, exist_ok=True)
    session = os.path.join(OUT, "session.sqlite")
    new_session(session, KIT)
    with cr.work_db.use_db(session, cr.work_db.WorkDB.Mode.open) as db:
        for item in list(db.work_items):
            if name_of(item) in outcomes:
                worker, output, test, diff = outcomes[name_of(item)]
                db.set_result(item.job_id, WorkResult(
                    worker_outcome=WorkerOutcome(worker), output=output,
                    test_outcome=test and TestOutcome(test), diff=diff))
        report(db, version, min_score)


def main(argv):
    if argv[:1] == ["check"]:
        return check()
    if argv[:1] == ["table"]:
        return check_table()
    workers, min_score, resume = min(4, os.cpu_count() or 1), 0.0, False
    part, folder = (1, 1), None
    arguments = list(argv)
    while arguments:
        argument = arguments.pop(0)
        if argument == "--workers" and arguments:
            workers = max(1, int(arguments.pop(0)))
        elif argument == "--min-score" and arguments:
            min_score = float(arguments.pop(0))
        elif argument == "--confirm":
            os.environ["MUTATION_CONFIRM"] = "1"
        elif argument == "--resume":
            resume = True
        elif argument == "--part" and re.match(r"[1-9]\d*/[1-9]\d*$", "".join(arguments[:1])):
            number, parts = arguments.pop(0).split("/")
            part = int(number), int(parts)
        elif argument == "--merge" and arguments:
            folder = arguments.pop(0)
        else:
            sys.exit(__doc__.strip())
    if folder:
        merge(folder, min_score)
    else:
        run(workers, min_score, resume, part)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
