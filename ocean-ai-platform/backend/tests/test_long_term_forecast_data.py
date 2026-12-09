"""Isolated synthetic source fixtures; no real observations or model fitting."""
from datetime import datetime, timedelta
from pathlib import Path
import json

import numpy as np
import pytest

from app.services import long_term_forecast_data as data


def raw_row(clock, value=10, direction=350, station='DT_0001'):
    row = [''] * 60
    row[0], row[1], row[59] = station, clock, '2000-01-01 00:00:00'
    for col in data.COLUMNS:
        row[col] = str(value)
    row[35] = str(direction)
    return ','.join(row)


def fixture_plan(tmp_path, rows):
    source = tmp_path / 'source'
    path = source / '01_raw' / '조위관측소' / '20030101-20031231-DT_0001-all.txt'
    path.parent.mkdir(parents=True)
    path.write_text('\n'.join(rows) + '\n', encoding='utf8')
    stat = path.stat()
    entry = dict(relative=str(path.relative_to(source)), station_code='DT_0001', bytes=stat.st_size, mtime_ns=stat.st_mtime_ns)
    inventory = dict(station_codes=['DT_0001'], files=[entry])
    plan = data.freeze_preparation(tmp_path / 'output', inventory, source_root=source)
    return plan, entry, tmp_path / 'output'


def test_native_second_offsets_duplicates_circular_direction_blank_qc(tmp_path):
    start = datetime(2003, 1, 1, 0, 0, 30)
    rows = [raw_row((start + timedelta(minutes=i)).isoformat(sep=' '), direction=350 if i % 2 else 10) for i in range(30)]
    rows.append(rows[0])  # identical clock/value must not increase the finite count
    plan, entry, output = fixture_plan(tmp_path, rows)
    receipt = data._hourly_cache_file(plan, entry, output)
    assert receipt['source_record_count'] == 31
    assert receipt['physical_line_indices_verified'] is True
    assert receipt['sql_min_receive_column_used_for_channel_availability'] is False
    assert receipt['raw_qc_ok_g_counts'] == [0] * 10
    with np.load(receipt['arrays']['path'], allow_pickle=False) as arrays:
        assert arrays['unique_finite_counts'][0].tolist() == [30] * 10
        assert arrays['hour_end_serial'][0] == data._serial('2003-01-01 01:00:00')
        assert arrays['means'][0, 0] == 10
        assert abs(arrays['means'][0, 10]) < 1e-12
        assert arrays['means'][0, 11] == pytest.approx(np.cos(np.deg2rad(10)))
        assert abs(arrays['direction_numeric_angle_degrees'][0] % 360) < 1e-8
        assert np.isnan(arrays['means'][1:, 0]).all()


def test_conflicting_clock_excludes_whole_channel_hour(tmp_path):
    start = datetime(2003, 1, 1, 0, 0, 30)
    rows = [raw_row((start + timedelta(minutes=i)).isoformat(sep=' ')) for i in range(31)]
    changed = rows[0].split(',')
    changed[2] = '99'
    rows.append(','.join(changed))
    plan, entry, output = fixture_plan(tmp_path, rows)
    receipt = data._hourly_cache_file(plan, entry, output)
    with np.load(receipt['arrays']['path'], allow_pickle=False) as arrays:
        assert arrays['conflicting_clock_counts'][0, 0] == 1
        assert np.isnan(arrays['means'][0, 0])
        assert arrays['means'][0, 5] == 10  # other channels remain independently valid


def test_cache_tamper_and_changed_source_are_rejected(tmp_path):
    rows = [raw_row(f'2003-01-01 00:{i:02}:30') for i in range(30)]
    plan, entry, output = fixture_plan(tmp_path, rows)
    receipt = data._hourly_cache_file(plan, entry, output)
    Path(receipt['arrays']['path']).write_bytes(b'tampered')
    with pytest.raises(ValueError, match='HOURLY_CACHE_HASH_MISMATCH'):
        data._hourly_cache_file(plan, entry, output)
    Path(plan['source_root'], entry['relative']).write_text('changed')
    with pytest.raises(ValueError, match='SOURCE_CHANGED_AFTER_SCOPE_FREEZE'):
        data._hourly_cache_file(plan, entry, output)


def test_short_training_and_changed_plan_are_rejected(tmp_path):
    with pytest.raises(ValueError, match='AT_LEAST_TEN_YEAR'):
        data.freeze_preparation(tmp_path, dict(station_codes=[], files=[]), source_root=tmp_path, train_start='2010-01-01', train_end='2016-01-01')
    plan, _, output = fixture_plan(tmp_path, [raw_row('2003-01-01 00:00:30')])
    plan['policy']['min_hour_samples'] = 1
    with pytest.raises(ValueError, match='PLAN_HASH_CHANGED'):
        data.prepare_all(plan, output)


def test_attempted_verified_failed_counters_are_distinct(tmp_path):
    plan, _, output = fixture_plan(tmp_path, ['malformed,not60columns'])
    result = data.prepare_all(plan, output)
    assert result['attempted_files'] == result['scanned_files'] == 1
    assert result['verified_files'] == 0
    assert result['failed_files'] == 1
    assert result['stations'][0]['readiness_status'] == 'PREPARATION_FAILED'
    assert result['training_performed'] is False
    assert result['performance_evaluated'] is False


def test_split_origin_release_and_all_target_purge():
    start = data._serial('2003-01-01 00:00:00')
    serial = np.arange(start, data._serial('2020-01-31 00:00:00') + 1)
    values = np.ones((len(serial), 12))
    policy = dict(train_start='2003-01-01', train_end='2016-01-01', validation_end='2017-01-01', test_origin_end='2020-01-01', target_tail_end='2020-01-31')
    rows, splits = data._common_indices(serial, values, 0, policy)
    assert all(splits.values())
    for member in rows:
        origin = member['origin_serial']
        boundary = data._serial(policy[dict(TRAIN='train_end', VALIDATION='validation_end', TEST='target_tail_end')[member['split']]])
        assert member['target_serial'] == [origin + h for h in data.HORIZON_HOURS]
        assert max(member['target_serial']) < boundary
        assert origin - 167 >= start
        if member['split'] == 'VALIDATION':
            assert origin >= data._serial(policy['train_end'])
        if member['split'] == 'TEST':
            assert origin >= data._serial(policy['validation_end'])


def test_dense_past_mask_effective_fit_gate_prevents_false_ready(tmp_path, monkeypatch):
    plan, _, _ = fixture_plan(tmp_path, [raw_row('2003-01-01 00:00:30')])
    plan['policy']['wind_direction_evidence'] = {'numeric_degree_encoding': True}
    serial = np.arange(data._serial('2003-01-01'), data._serial('2020-01-31'))
    values = np.ones((len(serial), 12))
    # More than 95% valid monthly hours, yet no complete 168-hour input window.
    values[::24, 7] = np.nan
    monkeypatch.setattr(data, '_load_station', lambda receipts: (serial, values))
    receipt = dict(schema_sha256='a' * 64, source={'sha256': 'b' * 64})
    summary = data._station_summary('DT_0001', [receipt], plan)
    assert summary['multivariate_train_months_at_minimum_coverage'] >= 120
    assert summary['effective_training_months'] == 0
    assert 'ACTUAL_FIT_TARGET_MONTHS_BELOW_TEN_YEARS' in summary['reason_codes']
    assert summary['readiness_status'] != 'READY'


def test_phase_scoping_and_lookback_share_frozen_population(tmp_path, monkeypatch):
    plan, _, output = fixture_plan(tmp_path, [raw_row('2003-01-01 00:00:30')])
    serial = np.arange(data._serial('2003-01-01'), data._serial('2020-01-31'))
    values = np.ones((len(serial), 12))
    values[:, 5] = np.arange(len(serial))
    monkeypatch.setattr(data, '_load_station', lambda receipts: (serial, values))
    data._save(output / 'station-DT_0001-private.json', dict(plan_sha256=plan['plan_sha256'], summary=dict(item_code=data.TIDES[5], target_array_index=5, readiness_status='READY'), receipts=[]))
    train = data.build_design_matrix(plan, ['DT_0001'], output, lookback_hours=6, feature_variant='UNIVARIATE')
    test = data.build_design_matrix(plan, ['DT_0001'], output, lookback_hours=168, feature_variant='MULTIVARIATE', include_splits=('TEST',))
    assert not train['splits']['TEST']
    assert not test['splits']['TRAIN'] and not test['splits']['VALIDATION']
    assert train['metadata']['common_population_sha256'] == test['metadata']['common_population_sha256']
    assert all(row['split'] != 'TEST' for row in train['membership'])
    assert test['x'].shape[1] == 168 * 5
    for row in test['x'][:5]:
        assert np.all(np.diff(row.reshape(168, 5)[:, 0]) == 1)
    with pytest.raises(ValueError, match='RESOURCE_BLOCKED'):
        data.build_design_matrix(plan, ['DT_0001'], output, lookback_hours=168, feature_variant='MULTIVARIATE', max_bytes=1)


def test_ie_dedicated_schema_hourly_minimum_and_exact_identity(tmp_path):
    from app.services.ie_legacy_schema import schema_for
    plan, _, output = fixture_plan(tmp_path, [raw_row('2003-01-01 00:00:30')])
    schema = schema_for('IE_0060', verify_sql=False)
    rows = []
    for minute in [0, 10, 20]:
        row = [''] * 186
        row[0], row[1] = 'IE_0060', f'2004-01-01 00:{minute:02}:30'
        for key, field in schema['fields'].items():
            row[field['value_column']] = '10' if key != 'direction' else '350'
        rows.append(','.join(row))
    path = Path(plan['source_root']) / '01_raw' / '해양과학기지' / '20040101-20041231-IE_0060-all.txt'
    path.parent.mkdir(parents=True)
    path.write_text('\n'.join(rows) + '\n', encoding='utf8')
    entry = dict(relative=str(path.relative_to(plan['source_root'])), station_code='IE_0060', bytes=path.stat().st_size, mtime_ns=path.stat().st_mtime_ns)
    plan['policy']['ie_source_schemas'] = {'IE_0060': schema}
    plan['policy']['ie_hourly_sample_policies'] = {'IE_0060:2004': {'fields': {key: {'minimum_unique_finite_clocks': 3} for key in schema['fields']}}}
    receipt = data._hourly_cache_file(plan, entry, output)
    assert receipt['channel_names'][0] == 'IOSLM.TD'
    assert receipt['schema_sha256'] == schema['schema_mapping_sha256']
    assert receipt['min_hour_samples_by_channel'] == [3] * 10
    with np.load(receipt['arrays']['path'], allow_pickle=False) as arrays:
        assert arrays['means'][0, 0] == 10
        assert np.isnan(arrays['means'][0, 1:7]).all()
