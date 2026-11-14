"""One copy of a long-running script at a time (BUILD_NOTES Entries 157, 158, 160). No API call.

    .venv/Scripts/python.exe eval/single_instance.py <name> -- <command> [args...]

Twice, two copies of a resume script ran at once and both wrote the same
result file. A second start, while the first is running, is now refused: the
message goes to stderr and the exit code is 75, without the command being run.

## How the lock is held

Not by a file that says "pid 1234 has this": whether that pid is still the
same program is a guess, and two starts that both judge a leftover file stale
can each delete the other's and both go ahead. The lock is an operating-system
lock on eval/.locks/<name>.lock, held on an open file for as long as this
process lives. The system gives it to exactly one process, and takes it back
the moment that process ends, however it ends. So:

- of several starts at the same instant, exactly one gets it;
- a lock left by a process that died is not held by anyone, and the next start
  simply gets it. It says so ("stale lock ... taking it over") when the file
  still names the dead process, which it does only if that process did not
  end cleanly.

The file also carries the pid, start time and command of whoever holds it, for
the refusal message. It is never deleted, only emptied on a clean release:
deleting it would let a start that had the old file open, and one that made a
new file, each hold "the" lock.

## The command dies with the lock

The lock is held by this process, not by the command it runs. If this process
were killed alone, the command would carry on with nobody holding the lock,
and a second copy could start beside it. On Windows the command is therefore
put in a job that the system ends when this process ends; on a termination
signal the command, and everything it started, is ended and waited for
before the lock is given up. So "the lock is free" means "the
command is not running".

## In a resume script

Put this guard at its top, with its own <NAME>:

    # One copy only. A second start, while this is running, is refused (eval/single_instance.py).
    if [ "${1:-}" != "--locked" ]; then
      exec .venv/Scripts/python.exe eval/single_instance.py <NAME> -- bash "$0" --locked "$@"
    fi
    shift

The first start re-runs the script under the lock with --locked, its own
arguments after it; a second start is refused at that exec. The scripts are
in eval/resume/ and are run from ai/. Python code can use `held(name)` or
`acquire`/`release` directly.

Exit codes of the command line: the command's own code; 75 if the lock is
held; 2 for bad usage; 127 if the command could not be started; 130 if
interrupted or terminated.

SINGLE_INSTANCE_LOCK_DIR, if set, replaces the lock directory. For tests.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

LOCK_DIR = Path(__file__).resolve().parent / ".locks"
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
EXIT_HELD = 75
# The byte the system lock is taken on: far past the few hundred bytes of text, so
# the text stays readable by a start that is about to be refused.
LOCK_BYTE = 1 << 30

_held_files: dict[str, int] = {}  # name -> the open file this process holds the lock on


class Held(Exception):
    """Another live process holds the lock."""

    def __init__(self, message: str, pid: int | None = None, started: float | None = None, command: str = ""):
        super().__init__(message)
        self.pid = pid
        self.started = started
        self.command = command


def lock_path(name: str) -> Path:
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValueError(f"bad lock name {name!r}: use letters, digits, dot, underscore, hyphen")
    return LOCK_DIR / f"{name}.lock"


# --- the system lock --------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    def _lock(fd: int) -> bool:
        os.lseek(fd, LOCK_BYTE, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        os.lseek(fd, LOCK_BYTE, os.SEEK_SET)
        try:
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
else:
    import fcntl

    def _lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fd: int) -> None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


def _read(fd: int) -> dict | None:
    """Who the file says holds it, or None when it is empty or not readable."""
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        info = json.loads(os.read(fd, 4096).decode("utf-8"))
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and isinstance(info.get("pid"), int) else None


def _stamp(t: float | None) -> str:
    return "an unknown time" if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def acquire(name: str, command: str = "", *, now=time.time) -> Path:
    """Take the lock, or raise `Held`. The lock lasts until `release`, or until this process ends."""
    path = lock_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    if name in _held_files or not _lock(fd):
        info = _read(fd) or {}
        os.close(fd)
        pid, started = info.get("pid"), info.get("started")
        who = f"pid {pid}, started {_stamp(started if started is not None else info.get('at'))}" if pid else "another process"
        raise Held(f"{name} is already running ({who}): {info.get('command', '')}. Not starting a second copy.",
                   pid, started, info.get("command", ""))

    # The lock is ours. Anything the file still says is from a process that did not end cleanly.
    left = _read(fd)
    if left is not None and left["pid"] != os.getpid():
        print(f"stale lock for {name} from pid {left['pid']} (no longer running); taking it over", file=sys.stderr)
    payload = json.dumps({"pid": os.getpid(), "started": process_started(os.getpid()), "at": now(), "command": command})
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    os.write(fd, payload.encode("utf-8"))
    os.fsync(fd)
    _held_files[name] = fd
    return path


def release(name: str) -> None:
    """Give the lock up, if this process holds it. It never touches a lock another process holds."""
    lock_path(name)
    fd = _held_files.pop(name, None)
    if fd is None:
        return
    try:
        os.ftruncate(fd, 0)  # emptied, never deleted: see the module docstring
        os.fsync(fd)
    except OSError:
        pass
    _unlock(fd)
    os.close(fd)


@contextmanager
def held(name: str, command: str = ""):
    acquire(name, command)
    try:
        yield
    finally:
        release(name)


# --- processes --------------------------------------------------------------

if sys.platform == "win32":
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _STILL_ACTIVE = 259
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
    _k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    _k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _k32.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID]

    def _query(pid: int) -> tuple[bool, float | None]:
        """(alive, creation time in epoch seconds or None)."""
        if pid <= 0:
            return False, None
        handle = _k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5, None  # access denied: it exists, and is not ours to ask about
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != _STILL_ACTIVE:
                return False, None
            c, e, k, u = (wintypes.FILETIME() for _ in range(4))
            if not _k32.GetProcessTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                return True, None
            return True, (((c.dwHighDateTime << 32) | c.dwLowDateTime) - 116444736000000000) / 1e7
        finally:
            _k32.CloseHandle(handle)

    class _BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimits), ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _Accounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_int64), ("TotalKernelTime", ctypes.c_int64),
                    ("ThisPeriodTotalUserTime", ctypes.c_int64), ("ThisPeriodTotalKernelTime", ctypes.c_int64),
                    ("TotalPageFaultCount", wintypes.DWORD), ("TotalProcesses", wintypes.DWORD),
                    ("ActiveProcesses", wintypes.DWORD), ("TotalTerminatedProcesses", wintypes.DWORD)]

    def _job_running() -> int | None:
        """How many processes are still running in the job, or None if it cannot be asked."""
        info = _Accounting()
        if not _k32.QueryInformationJobObject(_job, 1, ctypes.byref(info), ctypes.sizeof(info), None):  # 1: accounting
            return None
        return info.ActiveProcesses

    _job = None  # kept for the life of this process: the system ends the job when this handle closes

    def tie_to_this_process(child: subprocess.Popen) -> bool:
        """Have the system end `child`, and whatever it starts, when this process ends. True if it took."""
        global _job
        if _job is None:
            job = _k32.CreateJobObjectW(None, None)
            if not job:
                return False
            limits = _ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not _k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)):  # 9: extended limits
                _k32.CloseHandle(job)
                return False
            _job = job
        return bool(_k32.AssignProcessToJobObject(_job, wintypes.HANDLE(int(child._handle))))

    def end_command(child: subprocess.Popen) -> None:
        """End the command and everything it started, and wait for it, before the lock is given up."""
        if _job is not None:
            _k32.TerminateJobObject(_job, 1)
            # Ending a job is asked for, not finished, when the call returns. Wait until nothing in it
            # is running, so that the lock is free only once the whole command has gone.
            end = time.monotonic() + 15
            while (_job_running() or 0) > 0 and time.monotonic() < end:
                time.sleep(0.02)
        elif child.poll() is None:
            child.kill()
        child.wait()

    POPEN_ARGS: dict = {}
else:
    def _query(pid: int) -> tuple[bool, float | None]:
        if pid <= 0:
            return False, None
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False, None
        except PermissionError:
            pass
        except OSError:
            return False, None
        return True, None

    def tie_to_this_process(child: subprocess.Popen) -> bool:
        return False  # not done here: the termination handler below is what there is

    def end_command(child: subprocess.Popen) -> None:
        """End the command and everything it started (its own process group), and wait for it."""
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(child.pid, sig)
            except (ProcessLookupError, PermissionError):
                break
            try:
                child.wait(timeout=10)
                break
            except subprocess.TimeoutExpired:
                continue
        child.wait()

    POPEN_ARGS = {"start_new_session": True}  # its own group, so the whole of it can be ended


def process_alive(pid: int) -> bool:
    return _query(pid)[0]


def process_started(pid: int) -> float | None:
    alive, started = _query(pid)
    return started if alive else None


# --- command line -----------------------------------------------------------

USAGE = "usage: python eval/single_instance.py <name> -- <command> [args...]"


def main(argv: list[str]) -> int:
    global LOCK_DIR
    if os.environ.get("SINGLE_INSTANCE_LOCK_DIR"):
        LOCK_DIR = Path(os.environ["SINGLE_INSTANCE_LOCK_DIR"])
    if len(argv) < 3 or argv[1] != "--":
        print(USAGE, file=sys.stderr)
        return 2
    name, cmd = argv[0], argv[2:]
    try:
        lock_path(name)
    except ValueError as e:
        print(e, file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    try:
        acquire(name, " ".join(cmd))
    except Held as e:
        print(e, file=sys.stderr)
        return EXIT_HELD

    def on_term(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, on_term)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, on_term)
    child = None
    try:
        # The program is looked for along PATH, as a shell would. Left to Windows, "bash" is found
        # in System32 first, which is the WSL launcher and cannot see this script.
        child = subprocess.Popen([shutil.which(cmd[0]) or cmd[0], *cmd[1:]], **POPEN_ARGS)
        if sys.platform == "win32" and not tie_to_this_process(child):
            print(f"warning: {name}: the command could not be tied to this process; if this process is killed "
                  "alone, the command will carry on without the lock", file=sys.stderr)
        # Waited for in short steps, not one long wait: on Windows a single wait cannot be
        # interrupted, and the request to stop would not be heard until the command had ended.
        while child.poll() is None:
            time.sleep(0.2)
        return child.returncode
    except KeyboardInterrupt:
        # The whole of the command, not only its first process: a script's own subprocess
        # left running after the lock is given up is a second copy waiting to happen.
        if child is not None:
            end_command(child)
        return 130
    except OSError as e:
        print(f"could not run {cmd[0]}: {e}", file=sys.stderr)
        return 127
    finally:
        release(name)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
