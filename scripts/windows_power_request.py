#!/usr/bin/env python3
"""Windows 线程级电源请求：长跑期间阻止系统因空闲进入睡眠。"""
import ctypes
import sys
from contextlib import contextmanager

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _set_thread_execution_state(state):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    set_state = kernel32.SetThreadExecutionState
    set_state.argtypes = [ctypes.c_ulong]
    set_state.restype = ctypes.c_ulong
    previous = set_state(state)
    if previous == 0:
        raise ctypes.WinError(ctypes.get_last_error())
    return previous


@contextmanager
def keep_system_awake():
    if sys.platform != "win32":
        yield False
        return

    previous = _set_thread_execution_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
    try:
        yield True
    finally:
        try:
            _set_thread_execution_state(previous)
        except OSError:
            pass
