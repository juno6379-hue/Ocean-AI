"""Small synthetic Parquet fixtures; never access the operational lake or DB."""
from datetime import datetime, timedelta
from pathlib import Path
import gzip
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from app.services import all_observation_data as data


def scalar_rows(start='2024-01-01T00:00:30', count=30, value=10., minutes=1):
    return [dict(OBS_POST_ID='FIXTURE', OBS_ITEM_CODE='WATER_TEMP',
                 OBS_TIME=(datetime.fromisoformat(start) + timedelta(minutes=i * minutes)).isoformat(sep=' '),
                 OBS_VALUE=str(value), QC_FLAG='' if i % 2 else None, MQC_FLAG='UNINTERPRETED') for i in range(count)]


def fixture_catalog(tmp_path, raw_rows, *, grain=None):
    source = tmp_path / 'source'
    source.mkdir()
    path = source / 'raw.parquet'
    pq.write_table(pa.Table.from_pylist(raw_rows), path)
    stat = path.stat()
    asset = dict(file_index=0, source='GD_OBS_BU', path=str(path), root=str(source), sha256=data._hash(path),
                 source_sha256='a' * 64, bytes=stat.st_size, mtime_ns=stat.st_mtime_ns, month=None,
                 available_start=min(r['OBS_TIME'] for r in raw_rows), available_end=max(r['OBS_TIME'] for r in raw_rows))
    body = dict(schema_version=data.VERSION, files=[asset])
    binding = dict(snapshot='ISOLATED_SYNTHETIC_FIXTURE', asset_index_sha256=data.digest(body))
    semantics = dict(semantic_type='WATER_TEMPERATURE', representation='SCALAR', disposition='RAW_FIXTURE_ONLY',
                     scalar_forecast_eligible=True, reason_codes=['ISOLATED_SYNTHETIC'], unit_evidence=[])
    taxonomy = dict(items={'WATER_TEMP': semantics, 'WIND_DIRECT': {**semantics, 'representation': 'CIRCULAR_DEGREES', 'scalar_forecast_eligible': False}})
    row = dict(source_group='GD_OBS_BU', station_code='FIXTURE', item_code='WATER_TEMP',
               depth_step=None, depth_from=None, depth_to=None, month='2024-01-01',
               first_clock=asset['available_start'], last_clock=asset['available_end'], held_rows=len(raw_rows), numeric_rows=len(raw_rows))
    if grain:
        row.update(grain)
    packet = data._build_packet([row], [asset], taxonomy, binding)
    root = tmp_path / 'output'
    data._write(root / 'source-assets.json', body)
    data._write(root / 'inventory.json', packet)
    return root, path, packet['channels'][0]


def load(root, choice, start='2024-01-01T00:00:00', end='2024-01-01T02:00:00'):
    return data.load_scalar_series(choice['choice_id'], start, end, output_root=root,
                                  sampling_train_start='2023-01-01T00:00:00', sampling_train_end='2024-12-31T00:00:00')


def test_exact_native_seconds_duplicate_dedup_and_hour_end_lineage(tmp_path):
    rows = scalar_rows()
    rows.append(dict(rows[0]))
    root, _, choice = fixture_catalog(tmp_path, rows)
    packet = load(root, choice, end='2025-01-01T00:00:00')
    assert packet['sampling_policy']['native_cadence_seconds'] == 60
    assert packet['sampling_policy']['minimum_unique_finite_clocks'] == 30
    assert len(packet['rows']) == 1
    row = packet['rows'][0]
    assert row['observed_at_native'] == '2024-01-01T01:00:00'
    assert row['value'] == 10 and row['unique_finite_observations'] == 30
    assert row['matching_raw_rows'] == 31
    assert row['source_refs'][0]['first_parquet_row_number'] == 0
    assert row['source_refs'][0]['last_parquet_row_number'] == 30
    assert packet['aggregation']['label'] == 'HOUR_END'
    counts = packet['audit']['source_qc_raw_literal_counts']
    assert {r['literal'] for r in counts} == {None, ''}
    saved = Path(packet['lineage_manifest']['path'])
    assert data._hash(saved) == packet['lineage_manifest']['sha256']
    decoded = json.loads(gzip.decompress(saved.read_bytes()))
    assert decoded['rows'] == packet['rows']
    assert decoded['dataset_sha256'] == data.digest({k: v for k, v in decoded.items() if k != 'dataset_sha256'})
    assert packet['unit'] is None and packet['approved'] is False


def test_conflicting_exact_clock_excludes_whole_hour_and_does_not_fill(tmp_path):
    rows = scalar_rows() + scalar_rows('2024-01-01T01:00:30', value=12.)
    rows.append({**rows[0], 'OBS_VALUE': '99'})
    root, _, choice = fixture_catalog(tmp_path, rows)
    packet = load(root, choice, end='2025-01-01T00:00:00')
    assert [r['observed_at_native'] for r in packet['rows']] == ['2024-01-01T02:00:00']
    assert packet['audit']['conflicting_hour_bins_excluded'] == 1
    assert packet['rows'][0]['value'] == 12.


def test_cadence_is_train_only_and_pretest_end_is_exclusive(tmp_path):
    rows = scalar_rows() + scalar_rows('2025-01-01T00:00:00', count=12, minutes=5, value=20.)
    root, _, choice = fixture_catalog(tmp_path, rows)
    packet = load(root, choice, end='2025-01-01T00:00:00')
    assert packet['sampling_policy']['cadence_fit'] == 'TRAIN_CLOCKS_ONLY'
    assert packet['sampling_policy']['native_cadence_seconds'] == 60
    assert all(r['observed_at_native'] < '2025-01-01T00:00:00' for r in packet['rows'])
    with pytest.raises(data.DataError, match='NO_QUALIFIED_HOURLY'):
        load(root, choice, start='2025-01-01T00:00:00', end='2025-01-01T02:00:00')


def test_inventory_preserves_grain_null_zero_and_non_scalar_items():
    semantics = dict(semantic_type='CURRENT_SPEED', representation='SCALAR', disposition='CONDITIONAL', scalar_forecast_eligible=True, reason_codes=[], unit_evidence=[])
    taxonomy = dict(items={'CURRENT_SPEED': semantics, 'GNSS_X': {**semantics, 'representation': 'COORDINATE_COMPONENT', 'scalar_forecast_eligible': False}})
    base = dict(source_group='GD_OBS_VBU', station_code='S', item_code='CURRENT_SPEED', depth_step=None,
                depth_from=None, depth_to=None, month='2024-01-01', held_rows=3, numeric_rows=3,
                first_clock='2024-01-01T00:00:00', last_clock='2024-01-01T01:00:00')
    packet = data._build_packet([base, {**base, 'depth_step': '0'}, {**base, 'item_code': 'GNSS_X'}], [], taxonomy, {'snapshot': 'FIXTURE'})
    assert packet['summary']['channels'] == 3
    assert len({c['choice_id'] for c in packet['channels']}) == 3
    assert {c['grain']['depth_step'] for c in packet['channels'] if c['item'] == 'CURRENT_SPEED'} == {None, '0'}
    gnss = next(c for c in packet['channels'] if c['item'] == 'GNSS_X')
    assert gnss['representation'] == 'COORDINATE_COMPONENT' and not gnss['scalar_forecast_eligible']
    assert packet['additional_source_scopes'][0]['full_raw_historical_inventory_complete'] is False


def test_catalog_get_never_queries_hashes_or_writes_source(tmp_path, monkeypatch):
    root, _, _ = fixture_catalog(tmp_path, scalar_rows())
    monkeypatch.setattr(data, '_hash', lambda *a: pytest.fail('GET must not hash any source file'))
    monkeypatch.setattr(data, '_write', lambda *a: pytest.fail('GET must not write a cache'))
    packet = data.public_catalog(root)
    assert packet['choices'] is packet['channels']
    assert packet['study_policy']['test_end'] == '2026-07-01T00:00:00'
    assert packet['study_policy']['diagnostic_used_for_selection_or_official_test'] is False


def test_changed_source_and_tampered_inventory_rejected(tmp_path):
    root, path, choice = fixture_catalog(tmp_path, scalar_rows())
    path.write_bytes(b'tampered')
    with pytest.raises(data.DataError, match='SOURCE_CHANGED_AFTER_INVENTORY'):
        load(root, choice, end='2025-01-01T00:00:00')
    packet = json.loads((root / 'inventory.json').read_bytes())
    packet['channels'][0]['item'] = 'CHANGED'
    (root / 'inventory.json').write_text(json.dumps(packet))
    with pytest.raises(data.DataError, match='INVENTORY_CHANGED'):
        data.public_catalog(root)


def test_offsets_and_non_scalar_targets_are_not_coerced(tmp_path):
    root, _, choice = fixture_catalog(tmp_path, scalar_rows())
    with pytest.raises(data.DataError, match='EXPLICIT_NATIVE_CLOCK'):
        load(root, choice, start='2024-01-01T00:00:00+09:00', end='2025-01-01T00:00:00')
    packet = json.loads((root / 'inventory.json').read_bytes())
    packet['channels'][0]['representation'] = 'CIRCULAR_DEGREES'
    packet['channels'][0]['scalar_forecast_eligible'] = False
    body = {k: v for k, v in packet.items() if k not in {'inventory_sha256', 'catalog_sha256'}}
    packet['inventory_sha256'] = data.digest(body)
    packet['catalog_sha256'] = packet['inventory_sha256']
    data._write(root / 'inventory.json', packet)
    with pytest.raises(data.DataError, match='NONSCALAR'):
        load(root, choice, end='2025-01-01T00:00:00')


def test_hourly_row_limit_never_silently_samples_or_truncates(tmp_path):
    root, _, choice = fixture_catalog(tmp_path, scalar_rows() + scalar_rows('2024-01-01T01:00:30'))
    with pytest.raises(data.DataError, match='ROW_BOUND_EXCEEDED'):
        data.load_scalar_series(choice['choice_id'], '2024-01-01T00:00:00', '2025-01-01T00:00:00',
                                max_rows=1, output_root=root, sampling_train_start='2023-01-01T00:00:00',
                                sampling_train_end='2024-12-31T00:00:00')
