import csv
import errno
import io

import pytest

from app.core import publication_io as files


def test_share_lock_retry_returns_complete_original_bytes():
    state = {'time': 0., 'calls': 0}
    def read():
        state['calls'] += 1
        if state['calls'] <= 2:
            error = PermissionError(errno.EACCES, 'isolated share lock'); error.winerror = 32
            raise error
        return b'complete and unchanged'
    def sleep(delay): state['time'] += delay
    assert files.read_bytes('unused', _read=read, _clock=lambda: state['time'], _sleep=sleep) == b'complete and unchanged'
    assert state['calls'] == 3 and 0 < state['time'] < 2


def test_permanent_denial_is_bounded_and_not_published_as_success():
    state = {'time': 0.}
    def read(): raise PermissionError(errno.EACCES, 'permanent denial')
    def sleep(delay): state['time'] += delay
    with pytest.raises(PermissionError):
        files.read_bytes('unused', timeout_seconds=.12, _read=read, _clock=lambda: state['time'], _sleep=sleep)
    assert .12 <= state['time'] < .13


def test_missing_or_invalid_content_is_not_retried():
    def read(): raise FileNotFoundError('not ready')
    def sleep(_): raise AssertionError('Must not retry missing source')
    with pytest.raises(FileNotFoundError): files.read_bytes('unused', _read=read, _sleep=sleep)


@pytest.mark.parametrize('timeout', [True, -1, 11, float('nan'), float('inf'), '2'])
def test_unbounded_or_invalid_timeouts_are_rejected(timeout):
    with pytest.raises(ValueError): files.read_bytes('unused', timeout_seconds=timeout)


def test_incomplete_write_leaves_last_publication_unchanged(tmp_path):
    path = tmp_path / 'scores.csv'; path.write_bytes(b'last verified scores')
    with pytest.raises(RuntimeError):
        with files.text_writer(path) as stream:
            stream.write('partial output')
            assert path.read_bytes() == b'last verified scores'
            raise RuntimeError('Simulated publisher interruption')
    assert path.read_bytes() == b'last verified scores'
    assert list(tmp_path.glob('*.tmp')) == []


def test_atomic_csv_matches_original_writer_bytes_and_only_replaces_on_close(tmp_path):
    path = tmp_path / 'scores.csv'; path.write_bytes(b'old')
    rows = [{'item': '수온', 'rmse': .123, 'note': 'same,quoted"text'}]
    original = io.StringIO(newline=''); writer = csv.DictWriter(original, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader(); writer.writerows(rows)
    with files.text_writer(path, encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)
        assert path.read_bytes() == b'old'
    assert path.read_bytes() == original.getvalue().encode('utf-8-sig')
    assert not list(tmp_path.glob('*.tmp'))
