"""프롬프트를 받는 CLI와 그 자손을 한 단위로 관리합니다."""

from contextlib import contextmanager
import os
import signal
import subprocess
import time


if os.name == "nt":
    import ctypes as ct
    from ctypes.wintypes import BOOL, DWORD, HANDLE

    class BasicLimits(ct.Structure):
        _fields_ = [("process_time", ct.c_longlong), ("job_time", ct.c_longlong),
                    ("flags", DWORD), ("min_ws", ct.c_size_t), ("max_ws", ct.c_size_t),
                    ("active", DWORD), ("affinity", ct.c_size_t), ("priority", DWORD),
                    ("scheduling", DWORD)]

    class ExtendedLimits(ct.Structure):
        _fields_ = [("basic", BasicLimits), ("io", ct.c_ulonglong * 6),
                    ("memory", ct.c_size_t * 4)]

    kernel = ct.WinDLL("kernel32", use_last_error=True)

    def _api(name, result, *args):
        fn = getattr(kernel, name)
        fn.restype, fn.argtypes = result, args
        return fn

    create = _api("CreateJobObjectW", HANDLE, ct.c_void_p, ct.c_wchar_p)
    configure = _api("SetInformationJobObject", BOOL, HANDLE, DWORD, ct.c_void_p, DWORD)
    assign = _api("AssignProcessToJobObject", BOOL, HANDLE, HANDLE)
    terminate = _api("TerminateJobObject", BOOL, HANDLE, DWORD)
    close = _api("CloseHandle", BOOL, HANDLE)
    # Popen은 기본 스레드 핸들을 닫으므로 프로세스 핸들로 재개합니다.
    resume = ct.WinDLL("ntdll").NtResumeProcess
    resume.argtypes, resume.restype = [HANDLE], ct.c_long

    def _check(value):
        if not value:
            raise ct.WinError(ct.get_last_error())
        return value


STOP_TIMEOUT = 10


class TerminationUnconfirmed(Exception):
    def __init__(self, pid):
        super().__init__("종료 확인 실패 · PID %d" % pid)


def _taskkill(pid, deadline):
    # taskkill 자체도 Popen.__exit__에서 무기한 기다리지 않습니다.
    try:
        task = subprocess.Popen(["taskkill", "/PID", str(pid), "/T", "/F"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            task.wait(timeout=max(0, deadline - time.monotonic()) / 2)
        except subprocess.TimeoutExpired:
            task.kill()
    except OSError:
        pass


def _stop_and_wait(p, stop_group):
    deadline = time.monotonic() + STOP_TIMEOUT
    try:
        stop_group()
    except OSError:
        if os.name == "nt":
            _taskkill(p.pid, deadline)
        try:
            p.kill()
        except OSError:
            pass
    try:
        p.wait(timeout=max(0, deadline - time.monotonic()))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TerminationUnconfirmed(p.pid) from exc


@contextmanager
def _child(args, options, stop, file_io):
    p = subprocess.Popen(args, **options)
    if not file_io:
        with p:
            try:
                yield p
            finally:
                if p.returncode is None:
                    stop(p)
        return
    # 파일은 호출자가 닫습니다. Popen 컨텍스트는 마지막에 기한 없이 기다립니다.
    try:
        yield p
    finally:
        if p.returncode is None:
            _stop_and_wait(p, lambda: stop(p))


@contextmanager
def cli_process(args, cwd, env, *, files=None):
    options = dict(cwd=str(cwd), env=env, stdin=subprocess.PIPE,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if files is not None:
        options.update(stdin=files[0], stdout=files[1], stderr=subprocess.STDOUT)
    if os.name != "nt":
        def stop_group(proc):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

        options.update(start_new_session=True)
        with _child(args, options, stop_group, files is not None) as p:
            yield p, lambda: stop_group(p)
        return

    job = _check(create(None, None))
    try:
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _check(configure(job, 9, ct.byref(limits), ct.sizeof(limits)))
        flags = subprocess.CREATE_NO_WINDOW | 0x00000004  # CREATE_SUSPENDED
        options.update(creationflags=flags)

        assigned = False

        def stop_job(proc):
            if assigned:
                _check(terminate(job, 124))
            else:
                proc.kill()

        with _child(args, options, stop_job, files is not None) as p:
            _check(assign(job, int(p._handle)))
            assigned = True
            status = resume(int(p._handle))
            if status < 0:
                raise OSError("NtResumeProcess failed: %08x" % (status & 0xffffffff))
            yield p, lambda: stop_job(p)
    finally:
        _check(close(job))
