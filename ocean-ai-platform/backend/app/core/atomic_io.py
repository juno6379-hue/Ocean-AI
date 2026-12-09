"""Bounded retry of Windows reader/share locks during atomic replacement.

Only PermissionError with WinError 5 or 32 is retried. The source/destination,
complete bytes and original os.replace operation are unchanged. Persistent and
unrelated failures remain failures. Installing the wrapper affects this Python
process only, including pathlib.Path.replace's calls to os.replace.
"""
from __future__ import annotations

import functools
import math
import os
import time


VERSION = "windows-atomic-replace-retry-1"
DEFAULT_TIMEOUT_SECONDS = 2.0
RETRY_WINERRORS = frozenset({5, 32})
_ORIGINAL_OS_REPLACE = getattr(os.replace, "__ocean_original_replace__", os.replace)


def _timeout(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 10:
        raise ValueError("Atomic replacement retry timeout must be finite seconds between 0 and 10")
    return float(value)


def replace_with_retry(source, destination, *args, timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
                       _replace=None, _clock=None, _sleep=None, **kwargs):
    """Replace atomically, retrying only transient Windows PermissionError 5/32.

    Injection arguments support deterministic tests and reuse with a previously
    captured native replacement function. There is no filesystem mutation other
    than the original replacement operation.
    """
    timeout = _timeout(timeout_seconds)
    operation = _ORIGINAL_OS_REPLACE if _replace is None else _replace
    clock = time.monotonic if _clock is None else _clock
    sleep = time.sleep if _sleep is None else _sleep
    deadline = clock() + timeout
    delay = .01
    while True:
        try:
            return operation(source, destination, *args, **kwargs)
        except PermissionError as error:
            if getattr(error, "winerror", None) not in RETRY_WINERRORS:
                raise
            remaining = deadline - clock()
            if remaining <= 0:
                raise
            sleep(min(delay, remaining))
            delay = min(delay * 2., .1)


def install_os_replace_retry(*, timeout_seconds=DEFAULT_TIMEOUT_SECONDS):
    """Install once in the current process, preserving the captured native call."""
    timeout = _timeout(timeout_seconds)
    current = os.replace
    if getattr(current, "__ocean_atomic_io_retry__", False):
        if current.__ocean_atomic_io_timeout_seconds__ != timeout:
            raise ValueError("Atomic replacement retry is already installed with a different timeout")
        return current
    original = getattr(current, "__ocean_original_replace__", current)

    @functools.wraps(original)
    def replacement(source, destination, *args, **kwargs):
        return replace_with_retry(source, destination, *args, timeout_seconds=timeout,
                                  _replace=original, **kwargs)

    replacement.__ocean_atomic_io_retry__ = True
    replacement.__ocean_atomic_io_version__ = VERSION
    replacement.__ocean_atomic_io_timeout_seconds__ = timeout
    replacement.__ocean_original_replace__ = original
    os.replace = replacement
    return replacement


def installation_info():
    operation = os.replace
    installed = bool(getattr(operation, "__ocean_atomic_io_retry__", False))
    return dict(schema_version=VERSION, installed=installed, process_local=True,
        timeout_seconds=getattr(operation, "__ocean_atomic_io_timeout_seconds__", None),
        retry_winerrors=sorted(RETRY_WINERRORS), retry_exception="PermissionError",
        persistent_errors_propagated=True, other_errors_retried=False,
        source_destination_arguments_unchanged=True, model_math_changed=False)
