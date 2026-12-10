"""Bounded share-lock reads and complete-file publication; no model computation."""
from contextlib import contextmanager
import errno
import math
import os
from pathlib import Path
import secrets
import time

from app.core.atomic_io import replace_with_retry


def read_bytes(path, *, timeout_seconds=2., _read=None, _clock=None, _sleep=None):
    if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not math.isfinite(timeout_seconds) or not 0 <= timeout_seconds <= 10:
        raise ValueError('Publication read timeout must be finite seconds from 0 through 10')
    operation = _read or Path(path).read_bytes
    clock, sleep = _clock or time.monotonic, _sleep or time.sleep
    deadline = clock() + timeout_seconds
    while True:
        try:
            return operation()
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in {None, 5, 32} or error.errno not in {None, errno.EACCES}:
                raise
            remaining = deadline - clock()
            if remaining <= 0:
                raise
            sleep(min(.05, remaining))


@contextmanager
def text_writer(path, *, encoding='utf-8', newline='\n'):
    path = Path(path)
    if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
        raise ValueError('Publication destination must not be a reparse point')
    temporary = path.with_name(path.name + '.' + secrets.token_hex(16) + '.tmp')
    try:
        with temporary.open('x', encoding=encoding, newline=newline) as stream:
            yield stream
            stream.flush()
            os.fsync(stream.fileno())
        replace_with_retry(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_text(path, text):
    with text_writer(path) as stream:
        stream.write(text)
