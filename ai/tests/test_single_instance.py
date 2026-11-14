"""The one-copy lock for long-running eval scripts (eval/single_instance.py).

Every test points the lock directory at tmp_path, so none touches eval/.locks/.
The CLI tests run the real script as a child process with SINGLE_INSTANCE_LOCK_DIR set.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1] / "eval"
sys.path.insert(0, str(EVAL_DIR))
import single_instance as si  # noqa: E402

CLI = str(EVAL_DIR / "single_instance.py")
RESUME_DIR = EVAL_DIR / "resume"


@pytest.fixture
def locks(tmp_path, monkeypatch):
    monkeypatch.setattr(si, "LOCK_DIR", tmp_path)
    yield tmp_path
    for name in list(si._held_files):
        si.release(name)


def cli(locks_dir, name, *cmd, **kw):
    env = {**os.environ, "SINGLE_INSTANCE_LOCK_DIR": str(locks_dir)}
    return subprocess.Popen([sys.executable, CLI, name, "--", *cmd], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **kw)


def sleeper(seconds):
    return [sys.executable, "-c", f"import time; time.sleep({seconds})"]


def holder_of(path: Path, timeout=20) -> dict:
    """What the lock file says, once someone has written it."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            text = path.read_text()
            if text.strip():
                return json.loads(text)
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    raise AssertionError(f"nobody took {path}")


def wait_until_dead(pid: int, timeout=20) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not si.process_alive(pid):
            return True
        time.sleep(0.05)
    return False


def free(name: str) -> bool:
    """Whether the lock can be taken now. Takes it and gives it straight back."""
    try:
        si.acquire(name)
    except si.Held:
        return False
    si.release(name)
    return True


HOLD = ("import sys, time; sys.path.insert(0, sys.argv[1]); import single_instance as si; "
        "from pathlib import Path; si.LOCK_DIR = Path(sys.argv[2]); si.acquire('job', 'the child'); time.sleep(60)")


# --- in one process ---------------------------------------------------------

def test_acquire_writes_who_holds_the_lock_and_release_empties_it_without_deleting_it(locks):
    path = si.acquire("job", "do things")
    data = json.loads(path.read_text())
    assert data["pid"] == os.getpid()
    assert data["command"] == "do things"
    si.release("job")
    assert path.exists(), "the file is emptied, never deleted (see the module docstring)"
    assert path.read_text() == ""
    assert free("job")


def test_a_second_acquire_while_the_first_is_held_is_refused_naming_pid_and_command(locks):
    si.acquire("job", "the long command")
    with pytest.raises(si.Held) as err:
        si.acquire("job", "another")
    assert err.value.pid == os.getpid()
    assert str(os.getpid()) in str(err.value)
    assert "the long command" in str(err.value)
    assert "already running" in str(err.value)
    assert json.loads((locks / "job.lock").read_text())["command"] == "the long command", "the refused start changed nothing"


def test_release_gives_the_lock_up_and_releasing_twice_or_unheld_is_harmless(locks):
    si.acquire("job")
    si.release("job")
    si.release("job")
    si.release("never-taken")
    assert free("job")


def test_held_releases_on_normal_exit_and_when_the_body_raises(locks):
    with si.held("job"):
        assert not free("job")
    assert free("job")
    with pytest.raises(RuntimeError):
        with si.held("job"):
            raise RuntimeError("boom")
    assert free("job")


@pytest.mark.parametrize("bad", ["../x", "a b", "", "a/b", "..\\x", None])
def test_an_invalid_name_is_rejected(locks, bad):
    for call in (si.lock_path, si.acquire, si.release):
        with pytest.raises(ValueError):
            call(bad)


def test_different_names_are_different_locks(locks):
    si.acquire("one")
    si.acquire("two")
    assert not free("one") and not free("two")


# --- between processes ------------------------------------------------------

def test_a_lock_held_by_another_live_process_is_refused_and_this_process_cannot_release_it(locks):
    child = subprocess.Popen([sys.executable, "-c", HOLD, str(EVAL_DIR), str(locks)])
    holder = None
    try:
        holder = holder_of(locks / "job.lock")["pid"]
        with pytest.raises(si.Held) as err:
            si.acquire("job")
        assert err.value.pid == holder
        assert "the child" in str(err.value)
        si.release("job")  # not ours: must do nothing
        assert not free("job"), "releasing a lock this process does not hold must not free it"
        assert json.loads((locks / "job.lock").read_text())["pid"] == holder
    finally:
        if holder:
            os.kill(holder, signal.SIGTERM)
        child.wait(timeout=30)


def test_a_lock_left_by_a_process_that_died_is_detected_and_taken_over(locks, capsys):
    child = subprocess.Popen([sys.executable, "-c", HOLD, str(EVAL_DIR), str(locks)])
    holder = holder_of(locks / "job.lock")["pid"]
    assert not free("job")
    os.kill(holder, signal.SIGTERM)  # killed, not a clean exit: the file still names it
    child.wait(timeout=30)
    assert wait_until_dead(holder)
    assert json.loads((locks / "job.lock").read_text())["pid"] == holder, "the dead process's name is still in the file"

    capsys.readouterr()
    path = si.acquire("job", "the next run")
    assert f"stale lock for job from pid {holder}" in capsys.readouterr().err
    assert json.loads(path.read_text())["pid"] == os.getpid()


def test_a_file_that_names_a_live_process_which_does_not_hold_the_lock_does_not_block(locks, capsys):
    # What a pid-in-a-file lock gets wrong: the name of a process is not the lock.
    # Here the file names THIS live test process's parent, and nobody holds the system lock.
    (locks / "job.lock").write_text(json.dumps({"pid": os.getppid(), "started": None, "at": 0, "command": "x"}))
    si.acquire("job")
    assert "stale lock for job" in capsys.readouterr().err


@pytest.mark.parametrize("junk", ["", "{not json", "[]", '{"pid": "seven"}'])
def test_a_file_that_cannot_be_read_is_not_a_lock(locks, junk):
    (locks / "job.lock").write_text(junk)
    path = si.acquire("job")
    assert json.loads(path.read_text())["pid"] == os.getpid()


def test_a_clean_exit_leaves_no_stale_message_for_the_next_start(locks, capsys):
    si.acquire("job")
    si.release("job")
    capsys.readouterr()
    si.acquire("job")
    assert "stale" not in capsys.readouterr().err


# --- the command line -------------------------------------------------------

def test_cli_runs_the_command_passes_its_exit_code_and_frees_the_lock(locks):
    p = cli(locks, "job", sys.executable, "-c", "import sys; sys.exit(3)")
    p.communicate(timeout=30)
    assert p.returncode == 3
    assert free("job")


def test_cli_second_start_exits_75_says_why_and_does_not_run_its_command(locks, tmp_path):
    marker = tmp_path / "marker.txt"
    first = cli(locks, "job", *sleeper(5))
    try:
        holder = holder_of(locks / "job.lock")["pid"]
        second = cli(locks, "job", sys.executable, "-c", f"open({str(marker)!r}, 'w').write('ran')")
        _, err = second.communicate(timeout=30)
        assert second.returncode == 75
        assert "already running" in err and str(holder) in err
        assert not marker.exists(), "the refused copy ran its command"
    finally:
        first.communicate(timeout=30)
    assert first.returncode == 0
    assert free("job")


@pytest.mark.parametrize("args", [[], ["job"], ["job", "--"], ["job", "x"], ["bad name", "--", "x"]])
def test_cli_bad_usage_exits_2(locks, args):
    env = {**os.environ, "SINGLE_INSTANCE_LOCK_DIR": str(locks)}
    r = subprocess.run([sys.executable, CLI, *args], env=env, capture_output=True, text=True, timeout=30)
    assert r.returncode == 2
    assert "usage" in r.stderr


def test_cli_a_command_that_cannot_be_started_exits_127_and_frees_the_lock(locks):
    p = cli(locks, "job", "no-such-program-here")
    p.communicate(timeout=30)
    assert p.returncode == 127
    assert free("job")


@pytest.mark.parametrize("starts", [6, 12])
def test_simultaneous_starts_let_exactly_one_run(locks, tmp_path, starts):
    shared = tmp_path / "shared.txt"
    code = f"import time; open({str(shared)!r}, 'a').write('x\\n'); time.sleep(3)"
    procs = [cli(locks, "job", sys.executable, "-c", code) for _ in range(starts)]
    for p in procs:
        p.communicate(timeout=90)
    assert sorted(p.returncode for p in procs) == [0] + [75] * (starts - 1)
    assert shared.read_text().count("x") == 1


def test_simultaneous_starts_over_a_stale_lock_still_let_exactly_one_run(locks, tmp_path):
    # The case a pid-in-a-file lock fails: several starts all find the same leftover lock.
    # Each could judge it stale, delete it, and go ahead. Exactly one must run.
    child = subprocess.Popen([sys.executable, "-c", HOLD, str(EVAL_DIR), str(locks)])
    holder = holder_of(locks / "job.lock")["pid"]
    os.kill(holder, signal.SIGTERM)
    child.wait(timeout=30)
    assert wait_until_dead(holder)

    for round_no in range(3):
        shared = tmp_path / f"shared-{round_no}.txt"
        code = f"import time; open({str(shared)!r}, 'a').write('x\\n'); time.sleep(2)"
        procs = [cli(locks, "job", sys.executable, "-c", code) for _ in range(8)]
        for p in procs:
            p.communicate(timeout=90)
        assert sorted(p.returncode for p in procs) == [0] + [75] * 7, f"round {round_no}"
        assert shared.read_text().count("x") == 1, f"round {round_no}"
        # Leave a stale file again for the next round: the name of a dead process.
        (locks / "job.lock").write_text(json.dumps({"pid": holder, "started": None, "at": 0, "command": "dead"}))


def test_different_names_do_not_block_each_other(locks):
    first = cli(locks, "one", *sleeper(3))
    try:
        holder_of(locks / "one.lock")
        second = cli(locks, "two", sys.executable, "-c", "pass")
        second.communicate(timeout=30)
        assert second.returncode == 0
    finally:
        first.communicate(timeout=30)
    assert first.returncode == 0


@pytest.mark.skipif(sys.platform != "win32", reason="the command is tied to the lock holder by a Windows job")
def test_killing_the_lock_holder_ends_its_command_so_a_free_lock_means_nothing_is_running(locks, tmp_path):
    pidfile = tmp_path / "command.pid"
    code = f"import os, time; open({str(pidfile)!r}, 'w').write(str(os.getpid())); time.sleep(120)"
    first = cli(locks, "job", sys.executable, "-c", code)
    holder = holder_of(locks / "job.lock")["pid"]
    end = time.time() + 20
    while not (pidfile.exists() and pidfile.read_text().strip()) and time.time() < end:
        time.sleep(0.05)
    command_pid = int(pidfile.read_text())
    assert si.process_alive(command_pid)

    os.kill(holder, signal.SIGTERM)  # on Windows this ends the process outright: no handler runs
    first.communicate(timeout=30)
    assert wait_until_dead(holder)
    assert wait_until_dead(command_pid), "the command outlived the process that held its lock"
    assert free("job")


@pytest.mark.skipif(sys.platform != "win32", reason="sends a console break, which is how Windows asks a process to stop")
def test_asked_to_stop_the_wrapper_ends_the_whole_command_before_freeing_the_lock(locks, tmp_path):
    # The command starts a process of its own, as a resume script does. Both ignore the break themselves,
    # so only the wrapper can end them.
    pids = tmp_path / "pids.txt"
    grandchild = "import signal, time; signal.signal(signal.SIGBREAK, signal.SIG_IGN); time.sleep(120)"
    code = ("import os, signal, subprocess, sys, time; signal.signal(signal.SIGBREAK, signal.SIG_IGN); "
            f"g = subprocess.Popen([sys.executable, '-c', {grandchild!r}]); "
            f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{g.pid}}'); time.sleep(120)")
    first = cli(locks, "job", sys.executable, "-c", code, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    holder_of(locks / "job.lock")
    end = time.time() + 20
    while not (pids.exists() and len(pids.read_text().split()) == 2) and time.time() < end:
        time.sleep(0.05)
    command_pid, grandchild_pid = (int(x) for x in pids.read_text().split())
    assert si.process_alive(command_pid) and si.process_alive(grandchild_pid)

    os.kill(first.pid, signal.CTRL_BREAK_EVENT)
    # The order is the point: the lock must not be free while any of the command is still running.
    # So watch, as closely as can be, for the moment it becomes free, and look then.
    end = time.time() + 40
    while time.time() < end and not free("job"):
        pass
    assert not si.process_alive(grandchild_pid), "the lock was free while a process the command started was still running"
    assert not si.process_alive(command_pid), "the lock was free while the command was still running"
    first.communicate(timeout=40)


@pytest.mark.skipif(sys.platform != "win32", reason="the command's processes are gathered in a Windows job")
def test_end_command_returns_only_when_the_whole_command_has_gone(tmp_path):
    # end_command's own promise, which the lock relies on: when it returns, nothing of the
    # command is left running, its own subprocesses included. Checked at once, with no waiting.
    pids = tmp_path / "pids.txt"
    grandchild = "import time; time.sleep(120)"
    code = (f"import os, subprocess, sys, time; g = subprocess.Popen([sys.executable, '-c', {grandchild!r}]); "
            f"open({str(pids)!r}, 'w').write(f'{{os.getpid()}} {{g.pid}}'); time.sleep(120)")
    child = subprocess.Popen([sys.executable, "-c", code])
    assert si.tie_to_this_process(child)
    end = time.time() + 20
    while not (pids.exists() and len(pids.read_text().split()) == 2) and time.time() < end:
        time.sleep(0.05)
    real, grand = (int(x) for x in pids.read_text().split())
    assert si.process_alive(real) and si.process_alive(grand)
    si.end_command(child)
    assert not si.process_alive(grand), "a process the command started was still running when end_command returned"
    assert not si.process_alive(real), "the command was still running when end_command returned"


def test_process_alive_is_true_for_this_process_and_false_for_one_that_ended():
    assert si.process_alive(os.getpid())
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert wait_until_dead(p.pid)
    assert si.process_started(p.pid) is None


# --- the resume scripts -----------------------------------------------------

GUARD = 'if [ "${1:-}" != "--locked" ]; then\n  exec .venv/Scripts/python.exe eval/single_instance.py '


def test_every_resume_script_starts_under_the_lock():
    scripts = sorted(RESUME_DIR.glob("*.sh"))
    assert scripts, "eval/resume/ holds the resume scripts"
    names = []
    for script in scripts:
        text = script.read_text(encoding="utf-8").replace("\r\n", "\n")
        at = text.find(GUARD)
        assert at >= 0, f"{script.name} does not start under the lock"
        # Nothing but comments, blank lines and `set` before the guard: no work happens outside the lock.
        for line in text[:at].splitlines():
            assert not line.strip() or line.startswith("#") or line.startswith("set "), f"{script.name}: {line!r} runs before the lock"
        rest = text[at + len(GUARD):]
        name = rest.split(" ", 1)[0]
        assert rest.startswith(f'{name} -- bash "$0" --locked "$@"\nfi\nshift\n'), f"{script.name}: the guard is not the one in single_instance.py"
        si.lock_path(name)
        names.append(name)
    assert len(set(names)) == len(names), "two resume scripts share a lock name"


def test_a_script_with_the_guard_cannot_be_started_twice(locks, tmp_path):
    import shutil
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is not on the path")
    ai = EVAL_DIR.parent
    ran = tmp_path / "ran.txt"
    script = tmp_path / "resume.sh"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "# One copy only.\n"
        'if [ "${1:-}" != "--locked" ]; then\n'
        f'  exec "{Path(sys.executable).as_posix()}" eval/single_instance.py guarded -- bash "$0" --locked "$@"\n'
        "fi\n"
        "shift\n"
        f'echo ran >> "{ran.as_posix()}"\n'
        "sleep 4\n", encoding="utf-8", newline="\n")
    env = {**os.environ, "SINGLE_INSTANCE_LOCK_DIR": str(locks)}
    start = lambda: subprocess.Popen([bash, script.as_posix()], cwd=ai, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    first = start()
    try:
        holder_of(locks / "guarded.lock")
        second = start()
        _, err = second.communicate(timeout=30)
        assert second.returncode == 75
        assert "already running" in err
    finally:
        first.communicate(timeout=30)
    assert first.returncode == 0
    assert ran.read_text().count("ran") == 1, "the body ran once: the second copy never reached it"
