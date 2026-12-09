"""Read-only I/O adapter for immutable all-observation benchmark comparisons.

The numerical producer and its frozen source file are unchanged. The original
compare function's bytecode, defaults and closure are reused in an isolated
globals dictionary whose one replaced dependency is the eager NPZ reader below.
No process-wide monkeypatch, model fitting or change to selection/metrics occurs.
"""
from __future__ import annotations

from types import FunctionType

import numpy as np

from app.services import all_observation_benchmark as benchmark


VERSION = 'all-observation-eager-query-1'
_KEYS = ('actual', 'predictions', 'pair_ids', 'origin_times', 'target_times')


def comparison(benchmark_id, task_id, *, root=None, candidate_ids=None, limit=2000, offset=0):
    """Same trusted snapshot and projection, reading each archive array once."""
    b = benchmark
    if not b._TASK.fullmatch(str(task_id)):
        raise b.BenchmarkError('CHANNEL_NOT_FOUND',404)
    b._integer(limit,1,2000,'LIMIT');b._integer(offset,0,100000,'OFFSET')
    folder = b._folder(benchmark_id,root)/task_id
    state = b._read(folder/'status.json')
    if not state.get('selection_frozen') or not state.get('test_evaluated'):
        raise b.BenchmarkError('TEST_NOT_READY',409)
    if b._hash(folder/'report.json')!=state['report_sha256']:
        raise b.BenchmarkError('REPORT_HASH_CHANGED',409)
    report = b._read(folder/'report.json')
    if b._hash(folder/'selector.json')!=report['selector_sha256']:
        raise b.BenchmarkError('SELECTOR_HASH_CHANGED',409)
    descriptor = report['comparison']
    if b._hash(folder/descriptor['name'])!=descriptor['sha256']:
        raise b.BenchmarkError('COMPARISON_HASH_CHANGED',409)
    all_ids = [candidate['candidate_id'] for candidate in report['candidates']]
    selected = candidate_ids or all_ids
    if not isinstance(selected,list) or not selected or len(selected)>30 or len(set(selected))!=len(selected) or set(selected)-set(all_ids):
        raise b.BenchmarkError('COMPARISON_MODEL_SELECTION_INVALID')
    indexes = [(key,all_ids.index(key)) for key in selected]
    with np.load(folder/descriptor['name'],allow_pickle=False) as archive:
        # NpzFile.__getitem__ decompresses the complete array each time. Keep
        # ndarrays outside the row/model loop, rather than repeating that I/O.
        arrays = {key:archive[key] for key in _KEYS}
    n = len(arrays['actual']);stop = min(n,offset+limit)
    rows = [dict(pair_id=str(arrays['pair_ids'][i]),origin_time=str(arrays['origin_times'][i]),
        target_times=arrays['target_times'][i].tolist(),actual=arrays['actual'][i].tolist(),
        predictions={key:arrays['predictions'][i,index].tolist() for key,index in indexes})
        for i in range(offset,stop)]
    return dict(schema_version='all-observation-comparison-1',benchmark_id=benchmark_id,task_id=task_id,
        choice=report['choice'],horizons_minutes=report['protocol']['horizons_minutes'],rows=rows,
        total_rows=n,returned_rows=len(rows),offset=offset,report_sha256=state['report_sha256'],
        selector_sha256=report['selector_sha256'],comparison_sha256=descriptor['sha256'],
        selected_candidate_id=report['selected_candidate_id'],selection_basis='VALIDATION_ONLY',markers=b.MARKERS)


def _with_comparison(function, reader):
    """Bind one dependency without mutating the producer module's globals."""
    globals_copy = dict(function.__globals__,comparison=reader)
    rebound = FunctionType(function.__code__,globals_copy,function.__name__,function.__defaults__,function.__closure__)
    rebound.__kwdefaults__ = None if function.__kwdefaults__ is None else dict(function.__kwdefaults__)
    rebound.__annotations__ = dict(function.__annotations__)
    rebound.__doc__ = function.__doc__
    rebound.__module__ = function.__module__
    return rebound


_COMPARE = _with_comparison(benchmark.compare,comparison)


def compare(campaign_id, job_id, expected_report_sha256, model_ids=None,
            horizon_hours=1, split='TEST', limit=2000, offset=0, *, root=None):
    """Preserve producer validation, context, full-population metrics and schema."""
    return _COMPARE(campaign_id,job_id,expected_report_sha256,model_ids,horizon_hours,
                    split,limit,offset,root=root)
