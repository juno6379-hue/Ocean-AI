"""Independent replay/publication boundary; fixtures are not actual model scores."""
import json
import math

import numpy as np
import pytest

from app.scripts import verify_fusion_expansion as replay


def direction(degrees):
    radians = np.deg2rad(degrees)
    return np.stack([np.sin(radians), np.cos(radians)], axis=-1)


def test_scalar_signed_bias_skill_and_constant_truth_are_defined_explicitly():
    actual = np.array([[1.], [3.]])
    score = replay.point_metrics(actual, actual+1, actual-2, 'SCALAR')
    assert score == dict(samples=2, mae=1., rmse=1., bias=1., r2=0., skill_vs_persistence=.5)
    constant = replay.point_metrics(np.ones((3, 1)), np.ones((3, 1)), np.ones((3, 1)), 'SCALAR')
    assert constant['r2'] is None and constant['skill_vs_persistence'] is None


def test_circular_wrap_and_circular_bias_have_known_answers_and_reject_zero_direction():
    score = replay.point_metrics(direction([359., 1.]), direction([1., 359.]), direction([349., 11.]), 'CIRCULAR')
    assert score['mae'] == pytest.approx(2.) and score['rmse'] == pytest.approx(2.)
    assert score['bias'] == pytest.approx(0., abs=1e-12)
    assert score['skill_vs_persistence'] == pytest.approx(.8) and score['r2'] is None
    with pytest.raises(ValueError, match='UNDEFINED_DIRECTION'):
        replay.point_metrics(direction([0.]), np.zeros((1, 2)), direction([0.]), 'CIRCULAR')


def test_vector_error_is_euclidean_and_never_a_signed_scalar_bias():
    actual = np.array([[0., 0.], [1., 2.]])
    score = replay.point_metrics(actual, actual+[3., 4.], actual+[6., 8.], 'VECTOR_UV')
    assert score == dict(samples=2, mae=5., rmse=5., bias=None, r2=None, skill_vs_persistence=.5)


@pytest.mark.parametrize('pred', [np.array([[math.nan]]), np.array([[math.inf]]), np.array([[1., 2.]])])
def test_missing_nonfinite_or_changed_population_cannot_be_verified(pred):
    with pytest.raises(ValueError, match='FIXED_FINITE'):
        replay.point_metrics(np.ones((1, 1)), pred, np.ones((1, 1)), 'SCALAR')


def test_publish_only_aggregate_validation_values_and_bind_exact_csv_bytes(tmp_path):
    proof = dict(schema_version=replay.VERSION, status='PASS', expansion_id='fexp-'+'a'*24,
                 metric_rows=[dict(campaign_id='fusion-'+'b'*24, case_id='fcase-'+'c'*24,
                                  split='VALIDATION', model_id='fm-test', mae=.125, rmse=.25)])
    output = replay.publish(tmp_path, proof)
    artifact = output['artifacts'][0]
    path = tmp_path/'docs'/artifact['file']
    assert artifact['sha256'] == replay.engine.sha(path)
    assert b'.125' in path.read_bytes() and b'\r\n' not in path.read_bytes()
    summary = json.loads((tmp_path/'docs'/'50_FUSION_EXPANSION_REPLAY.json').read_text())
    assert summary['metrics_split'] == 'SEPARATE_VALIDATION_AND_ALREADY_RELEASED_TEST'
    assert summary['independent_test_verified'] is False and summary['operational_writes'] == 0
    before = path.read_bytes()
    with pytest.raises(ValueError): replay.publish(tmp_path, {**proof, 'status': 'FAIL'})
    assert path.read_bytes() == before


def test_checker_cannot_open_a_closed_test_gate(tmp_path, monkeypatch):
    replay.engine.save(tmp_path/'plan.json', {})
    monkeypatch.setattr(replay.engine, '_directory', lambda *a, **k: tmp_path)
    monkeypatch.setattr(replay.engine, '_assert_environment', lambda *a: None)
    monkeypatch.setattr(replay.engine, 'get_campaign', lambda *a, **k: {'test_evaluated': False})
    def forbidden(*args, **kwargs): raise AssertionError('Closed TEST must never be read')
    monkeypatch.setattr(replay.engine, '_packet', forbidden)
    monkeypatch.setattr(replay.engine.data(), 'materialize_test', forbidden)
    result = replay.verify_campaign('fusion-'+'a'*24, root=tmp_path, split='TEST')
    assert result['status']=='NOT_READY' and result['verified_models']==0


def test_selector_oracle_uses_complete_groups_equal_nodes_and_rejects_test_reselection(tmp_path):
    plan = dict(candidates=[dict(group_id='g-a', model_id='a1'), dict(group_id='g-a', model_id='a2'),
                           dict(group_id='g-b', model_id='b1'), dict(group_id='g-incomplete', model_id='absent')],
                metadata=dict(horizons_minutes=[60], node_ids=['A','B']))
    # A-rich pooled origin counts cannot overwhelm node B: counts don't enter
    # the selector. Missing fixed seed prevents a group from being eligible.
    rows = [dict(model_id=m, node_id=n, horizon_minutes=60, mae=v) for m,n,v in
            [('a1','A',0.),('a1','B',10.),('a2','A',0.),('a2','B',10.),('b1','A',4.),('b1','B',4.)]]
    selector = dict(selected_by_horizon={'60':'g-b'}, selected_by_node_horizon={'A':{'60':'g-a'},'B':{'60':'g-b'}})
    replay.engine.save(tmp_path/'selector.json', selector)
    replay._check_selector(tmp_path, plan, rows)
    selector['selected_by_horizon']['60']='g-a'; replay.engine.save(tmp_path/'selector.json', selector)
    with pytest.raises(ValueError, match='GLOBAL_SELECTION_CHANGED'): replay._check_selector(tmp_path, plan, rows)
