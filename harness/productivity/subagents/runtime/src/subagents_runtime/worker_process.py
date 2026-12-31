"""Own only the native process family of a single run, never kill a saved PID."""

from __future__ import annotations

import os
import signal
import subprocess
import time

from .worker_providers import Refused


class Family:
    def __init__(self, argv, cwd, env):
        self.job = None
        options = dict(
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if os.name != "nt":
            self.proc = subprocess.Popen(argv, start_new_session=True, **options)
            return
        import ctypes as c
        from ctypes import wintypes as w

        k = c.WinDLL("kernel32", use_last_error=True)
        for name, result, args in (
            ("CreateJobObjectW", w.HANDLE, [w.LPVOID, w.LPCWSTR]),
            ("SetInformationJobObject", w.BOOL, [w.HANDLE, c.c_int, w.LPVOID, w.DWORD]),
            ("AssignProcessToJobObject", w.BOOL, [w.HANDLE, w.HANDLE]),
            ("TerminateJobObject", w.BOOL, [w.HANDLE, w.UINT]),
            (
                "QueryInformationJobObject",
                w.BOOL,
                [w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPVOID],
            ),
            ("CloseHandle", w.BOOL, [w.HANDLE]),
        ):
            f = getattr(k, name)
            f.restype = result
            f.argtypes = args
        # The primary thread handle is closed by subprocess.Popen. Resume the
        # *owned* suspended process handle, never seeking a thread by reusable ID.
        resume = c.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = [w.HANDLE]
        resume.restype = c.c_long

        class Limits(c.Structure):
            _fields_ = [
                ("processTime", c.c_int64),
                ("jobTime", c.c_int64),
                ("flags", w.DWORD),
                ("minWS", c.c_size_t),
                ("maxWS", c.c_size_t),
                ("activeLimit", w.DWORD),
                ("affinity", c.c_size_t),
                ("priority", w.DWORD),
                ("scheduling", w.DWORD),
            ]

        class Extended(c.Structure):
            _fields_ = [
                ("basic", Limits),
                ("io", c.c_uint64 * 6),
                ("memory", c.c_size_t * 4),
            ]

        self.k, self.job = k, k.CreateJobObjectW(None, None)
        if not self.job:
            raise Refused("process_family_unavailable")
        try:
            limits = Extended()
            limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(
                self.job, 9, c.byref(limits), c.sizeof(limits)
            ):
                raise Refused("process_family_unavailable")
            self.proc = subprocess.Popen(
                argv, creationflags=subprocess.CREATE_NO_WINDOW | 0x4, **options
            )
            try:
                if (
                    not k.AssignProcessToJobObject(self.job, int(self.proc._handle))
                    or resume(int(self.proc._handle)) != 0
                ):
                    raise Refused("process_family_unavailable")
            except BaseException:
                self.proc.kill()
                self.proc.wait()
                raise
        except BaseException:
            k.CloseHandle(self.job)
            raise

    def close(self):
        if self.job:
            import ctypes as c

            class Accounting(c.Structure):
                _fields_ = [
                    ("times", c.c_int64 * 4),
                    ("faults", c.c_uint32),
                    ("total", c.c_uint32),
                    ("active", c.c_uint32),
                    ("terminated", c.c_uint32),
                ]

            try:
                if not self.k.TerminateJobObject(self.job, 125):
                    raise Refused("process_family_uncertain")
                deadline = time.monotonic() + 5
                while True:
                    a = Accounting()
                    if not self.k.QueryInformationJobObject(
                        self.job, 1, c.byref(a), c.sizeof(a), None
                    ):
                        raise Refused("process_family_uncertain")
                    if not a.active:
                        break
                    if time.monotonic() >= deadline:
                        raise Refused("process_family_uncertain")
                    time.sleep(0.025)
            finally:
                self.k.CloseHandle(self.job)
        else:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        self.proc.wait(timeout=5)
