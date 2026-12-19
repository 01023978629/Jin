"""프롬프트를 받는 CLI와 그 자손을 한 단위로 관리합니다."""

from contextlib import contextmanager
import os
import signal
import subprocess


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


@contextmanager
def cli_process(args, cwd, env):
    options = dict(cwd=str(cwd), env=env, stdin=subprocess.PIPE,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if os.name != "nt":
        with subprocess.Popen(args, start_new_session=True, **options) as p:
            def stop_group():
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                yield p, stop_group
            finally:
                if p.returncode is None:
                    stop_group()
        return

    job = _check(create(None, None))
    try:
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _check(configure(job, 9, ct.byref(limits), ct.sizeof(limits)))
        flags = subprocess.CREATE_NO_WINDOW | 0x00000004  # CREATE_SUSPENDED
        with subprocess.Popen(args, creationflags=flags, **options) as p:
            try:
                _check(assign(job, int(p._handle)))
                status = resume(int(p._handle))
                if status < 0:
                    raise OSError("NtResumeProcess failed: %08x" % (status & 0xffffffff))
            except BaseException:
                p.kill()
                raise
            try:
                yield p, lambda: _check(terminate(job, 124))
            except BaseException:
                _check(terminate(job, 1))
                raise
    finally:
        _check(close(job))
