"""Independent synthetic timing/holdout tests. No operational DB or approvals."""
from copy import deepcopy
from datetime import datetime, timedelta
import numpy as np
import pytest
from app.services import prediction_lab as lab


BASE = datetime(2026, 7, 1)


def stamp(minutes):
    return (BASE + timedelta(minutes=minutes)).isoformat(sep=' ')


def packet_and_selection(minutes=None):
    minutes = list(range(1200)) if minutes is None else minutes
    rows = [dict(row_id='actual-shaped-synthetic-'+str(i), observed_at_native=stamp(m), value=float(m),
                 source_refs=[dict(sha256='1'*64, locator='synthetic-test-row='+str(i))])
            for i, m in enumerate(minutes)]
    choice = dict(kind='TIDE', unit=None, clock_basis='SYNTHETIC_TEST_NATIVE_CLOCK')
    packet = dict(choice=choice, rows=rows, files=[])
    selection = dict(start=stamp(0), end=stamp(1200), train_end=stamp(500), validation_end=stamp(850),
                     lookback_steps=12, horizons_minutes=[10,30], horizon_minutes=30,
                     current_encoding='RAW_SCALAR', model_ids=['Persistence','Ridge'], alphas=[0.1, 1.],
                     parameters={}, device='CPU', epochs=2, seasonal_period_minutes=60)
    return packet, selection


def test_exact_clock_horizon_feature_and_target_split_invariants():
    packet, selection = packet_and_selection()
    snapshot, metadata = lab.build_dataset(packet, selection)
    by_id = {r['row_id']: r for r in snapshot['source_rows']}
    a, b = lab._native(selection['train_end']), lab._native(selection['validation_end'])
    for row in snapshot['membership']:
        origin = lab._native(row['origin_time'])
        for h, target, actual in zip(row['horizons_minutes'], row['target_times'], row['y']):
            assert lab._native(target) - origin == timedelta(minutes=h)
            assert actual == (lab._native(target)-BASE).total_seconds()/60
        feature_clocks = [lab._native(by_id[k]['observed_at_native']) for k in row['feature_row_ids']]
        assert feature_clocks[-1] == origin and max(feature_clocks) <= origin
        assert all((y-x).total_seconds() == 60 for x,y in zip(feature_clocks,feature_clocks[1:]))
        targets = [lab._native(t) for t in row['target_times']]
        assert all(t > origin for t in targets)
        if row['split'] == 'TRAIN': assert origin < a and max(targets) < a
        elif row['split'] == 'VALIDATION': assert a <= origin < b and max(targets) < b
        else: assert origin >= b
    assert metadata['split_counts']['TRAIN'] > 60


def test_duplicate_gap_and_nonfinite_rows_never_bridge_native_clock_windows():
    packet, selection = packet_and_selection()
    packet['rows'].append({**packet['rows'][200], 'row_id':'duplicate-clock-synthetic'})
    packet['rows'] = [row for row in packet['rows'] if row['observed_at_native'] != stamp(600)]
    next(row for row in packet['rows'] if row['observed_at_native'] == stamp(900))['value'] = float('nan')
    snapshot, metadata = lab.build_dataset(packet, selection)
    assert metadata['exclusions']['duplicate_clock_rows'] == 2
    assert metadata['exclusions']['missing_or_invalid_value'] == 1
    invalid = {lab._native(stamp(200)), lab._native(stamp(600)), lab._native(stamp(900))}
    by_id = {r['row_id']: r for r in snapshot['source_rows']}
    for row in snapshot['membership']:
        first = lab._native(by_id[row['feature_row_ids'][0]]['observed_at_native'])
        target = lab._native(row['target_time'])
        assert not any(first <= t <= target for t in invalid)


def test_seasonal_targets_use_exact_original_values_at_or_before_origin():
    packet, selection = packet_and_selection()
    selection.update(model_ids=['Persistence','SeasonalNaive','Ridge'],horizons_minutes=[10,60,180],horizon_minutes=180)
    snapshot, metadata = lab.build_dataset(packet, selection)
    for row in snapshot['membership']:
        origin = lab._native(row['origin_time'])
        for target, reference, value in zip(row['target_times'], row['seasonal_times'], row['seasonal_x']):
            target, reference = lab._native(target), lab._native(reference)
            assert reference <= origin
            assert (target-reference).total_seconds() % (60*60) == 0
            assert value == (reference-BASE).total_seconds()/60
    assert metadata['seasonal_reference_policy'] == 'EXACT_TARGET_MINUS_DECLARED_PERIOD_MULTIPLES_AT_OR_BEFORE_ORIGIN'


def test_test_values_do_not_change_fit_membership_predictions_or_validation_champion(tmp_path):
    packet, selection = packet_and_selection()
    snapshot, _ = lab.build_dataset(packet, selection)
    other = deepcopy(snapshot)
    # Perturb only held-out outcomes to isolate the candidate-selection boundary.
    for index in other['splits']['TEST']:
        other['membership'][index]['y'] = [v+50000 for v in other['membership'][index]['y']]
    a, b = tmp_path/'first', tmp_path/'second'
    a.mkdir(); b.mkdir()
    first, _, predictions = lab._fit(snapshot,selection,a,lambda *args:None)
    second, _, other_predictions = lab._fit(other,selection,b,lambda *args:None)
    assert first['selected_model_id'] == second['selected_model_id']
    for l, r in zip(first['candidates'],second['candidates']):
        assert l['fit_membership_sha256'] == r['fit_membership_sha256']
        assert l['validation'] == r['validation']
    for key in predictions['predictions']:
        np.testing.assert_allclose(predictions['predictions'][key],other_predictions['predictions'][key],rtol=0,atol=0)


def test_cadence_is_frozen_on_training_clocks_and_heldout_density_cannot_change_it():
    minutes = list(range(500)) + [500+i*0.5 for i in range(1000)] + list(range(1000,1200))
    packet, selection = packet_and_selection(minutes)
    selection.update(train_end=stamp(400),validation_end=stamp(500))
    snapshot, metadata = lab.build_dataset(packet, selection)
    assert metadata['cadence_seconds'] == 60
    assert metadata['split_counts']['TRAIN'] >= 60


def test_circular_metrics_wrap_and_constant_baseline_error_is_explicit():
    angles = np.deg2rad(np.array([359.,1.]))
    pred_angles = np.deg2rad(np.array([1.,359.]))
    actual = np.column_stack([np.cos(angles),np.sin(angles)])
    predicted = np.column_stack([np.cos(pred_angles),np.sin(pred_angles)])
    result = lab.metrics(actual,predicted,polar=True)
    assert result['direction_mae_degrees'] == pytest.approx(2.)
    result = lab.metrics(np.ones((3,1)),np.ones((3,1)),np.ones((3,1)))
    assert result['r2'] is None and result['skill_vs_persistence'] is None
    assert result['skill_reason'] == 'ZERO_BASELINE_ERROR'
