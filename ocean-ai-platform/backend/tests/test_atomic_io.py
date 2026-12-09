"""Atomic replacement retries: simulated deadlines and actual Windows reader locks."""
import ctypes
import errno
import os
from pathlib import Path
import threading
import time
import importlib
import json
import sys
import types

import pytest

from app.core import atomic_io


class Clock:
    def __init__(self):self.now=0.;self.sleeps=[]
    def time(self):return self.now
    def sleep(self,seconds):self.sleeps.append(seconds);self.now+=seconds


def permission(code):
    result=PermissionError(errno.EACCES,'test reader lock')
    result.winerror=code
    return result


def test_only_known_windows_permission_errors_are_retried_with_identical_call():
    clock=Clock();calls=[];errors=[permission(5),permission(32)]
    source=object();target=object()
    def replace(*args,**kwargs):
        calls.append((args,kwargs))
        if errors:raise errors.pop(0)
        return 'native-result'
    result=atomic_io.replace_with_retry(source,target,timeout_seconds=.2,_replace=replace,
        _clock=clock.time,_sleep=clock.sleep,src_dir_fd=11,dst_dir_fd=12)
    assert result=='native-result' and len(calls)==3
    assert all(args==(source,target) and kwargs=={'src_dir_fd':11,'dst_dir_fd':12} for args,kwargs in calls)
    assert clock.sleeps==[.01,.02]


def test_persistent_error_deadline_is_bounded_and_original_failure_propagates():
    clock=Clock();error=permission(5);calls=[]
    def replace(*args,**kwargs):calls.append(1);raise error
    with pytest.raises(PermissionError) as caught:
        atomic_io.replace_with_retry('a','b',timeout_seconds=.025,_replace=replace,_clock=clock.time,_sleep=clock.sleep)
    assert caught.value is error and len(calls)==3
    assert clock.now==pytest.approx(.025) and sum(clock.sleeps)==pytest.approx(.025)


@pytest.mark.parametrize('error',[permission(3),permission(None),FileNotFoundError('missing'),
    OSError(errno.EIO,'real I/O failure'),ValueError('unrelated'),KeyboardInterrupt()])
def test_unrelated_errors_are_never_retried_or_swallowed(error):
    clock=Clock();calls=[]
    def replace(*args,**kwargs):calls.append(1);raise error
    with pytest.raises(type(error)) as caught:
        atomic_io.replace_with_retry('a','b',_replace=replace,_clock=clock.time,_sleep=clock.sleep)
    assert caught.value is error and len(calls)==1 and clock.sleeps==[]


def test_non_permission_oserror_with_matching_winerror_still_is_not_retried():
    clock=Clock();error=OSError('non-PermissionError');error.winerror=5
    def replace(*args,**kwargs):raise error
    with pytest.raises(OSError) as caught:
        atomic_io.replace_with_retry('a','b',_replace=replace,_clock=clock.time,_sleep=clock.sleep)
    assert caught.value is error and not clock.sleeps


def test_zero_budget_attempts_once_and_invalid_budgets_do_no_io():
    calls=[]
    def replace(*args,**kwargs):calls.append(1);raise permission(32)
    with pytest.raises(PermissionError):atomic_io.replace_with_retry('a','b',timeout_seconds=0,_replace=replace)
    assert len(calls)==1
    for invalid in [-1,True,float('nan'),float('inf'),11,'2']:
        with pytest.raises(ValueError):atomic_io.replace_with_retry('a','b',timeout_seconds=invalid,_replace=replace)
    assert len(calls)==1


def test_install_is_process_local_idempotent_and_path_replace_uses_original(monkeypatch,tmp_path):
    native=os.replace;calls=[]
    def original(*args,**kwargs):calls.append((args,kwargs));return native(*args,**kwargs)
    monkeypatch.setattr(os,'replace',original)
    installed=atomic_io.install_os_replace_retry(timeout_seconds=.2)
    assert atomic_io.install_os_replace_retry(timeout_seconds=.2) is installed
    assert installed.__ocean_original_replace__ is original
    source=tmp_path/'new';target=tmp_path/'target';source.write_bytes(b'complete replacement');target.write_bytes(b'old')
    source.replace(target)
    assert target.read_bytes()==b'complete replacement' and not source.exists() and len(calls)==1
    assert atomic_io.installation_info()['installed'] is True
    with pytest.raises(ValueError,match='different timeout'):atomic_io.install_os_replace_retry(timeout_seconds=.3)


def _windows_reader(path):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[ctypes.c_wchar_p,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p,
        ctypes.c_ulong,ctypes.c_ulong,ctypes.c_void_p]
    kernel.CreateFileW.restype=ctypes.c_void_p
    kernel.CloseHandle.argtypes=[ctypes.c_void_p]
    handle=kernel.CreateFileW(str(path),0x80000000,1,None,3,0x80,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    return kernel,handle


@pytest.mark.skipif(os.name!='nt',reason='actual Windows share-mode behavior')
def test_actual_windows_reader_lock_release_retries_and_preserves_complete_bytes(tmp_path):
    source=tmp_path/'new';target=tmp_path/'target';new=b'NEW COMPLETE CONTENT\x00'*4096;old=b'OLD COMPLETE CONTENT'
    source.write_bytes(new);target.write_bytes(old);kernel,handle=_windows_reader(target)
    failures=[];released=threading.Event()
    def release():kernel.CloseHandle(handle);released.set()
    timer=threading.Timer(.08,release);timer.start()
    def tracked(*args,**kwargs):
        try:return atomic_io._ORIGINAL_OS_REPLACE(*args,**kwargs)
        except PermissionError as error:
            failures.append(error.winerror)
            assert target.read_bytes()==old and source.read_bytes()==new
            raise
    try:atomic_io.replace_with_retry(source,target,timeout_seconds=1.,_replace=tracked)
    finally:
        timer.join()
        if not released.is_set():kernel.CloseHandle(handle)
    assert failures and set(failures)<={5,32}
    assert target.read_bytes()==new and not source.exists()


@pytest.mark.skipif(os.name!='nt',reason='actual Windows share-mode behavior')
def test_actual_persistent_windows_reader_lock_does_not_report_success(tmp_path):
    source=tmp_path/'new';target=tmp_path/'target';source.write_bytes(b'new');target.write_bytes(b'old')
    kernel,handle=_windows_reader(target)
    try:
        with pytest.raises(PermissionError) as caught:
            atomic_io.replace_with_retry(source,target,timeout_seconds=.05)
        assert caught.value.winerror in {5,32}
        assert source.read_bytes()==b'new' and target.read_bytes()==b'old'
    finally:kernel.CloseHandle(handle)


def test_cli_installs_replacement_before_accessing_runner_import(monkeypatch,capsys):
    monkeypatch.setattr(os,'replace',atomic_io._ORIGINAL_OS_REPLACE)
    accesses=[]
    class GuardedRunner(types.ModuleType):
        def __getattr__(self,name):
            if name not in {'run_campaign','request_stop'}:raise AttributeError(name)
            assert getattr(os.replace,'__ocean_atomic_io_retry__',False)
            accesses.append(name)
            return lambda *args,**kwargs:{'control_requested':True}
    monkeypatch.setitem(sys.modules,'app.services.long_term_forecast_runner',GuardedRunner('app.services.long_term_forecast_runner'))
    monkeypatch.setattr(sys,'argv',['run_long_term_forecast','--study-id','unit-test','--request-stop'])
    cli=importlib.import_module('app.scripts.run_long_term_forecast');importlib.reload(cli)
    cli.main()
    assert 'run_campaign' in accesses and 'request_stop' in accesses
    assert json.loads(capsys.readouterr().out)=={'control_requested':True}
