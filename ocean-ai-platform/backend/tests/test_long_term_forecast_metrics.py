"""Isolated synthetic C-evaluator results, never evidence of a real TEST run."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest
import pyarrow.parquet as pq

from app.services import long_term_forecast_metrics as metrics
from app.services import long_term_forecast_study as study
from app.services import long_term_forecast_evaluation as evaluation
from app.services import prediction_lab as lab


_loader = importlib.util.spec_from_file_location('metrics_synthetic_protocol_helpers', Path(__file__).with_name('test_long_term_forecast_evaluation.py'))
helpers = importlib.util.module_from_spec(_loader); _loader.loader.exec_module(helpers)


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(study, 'ROOT', tmp_path / 'campaigns')
    p = helpers.protocol()
    selector = evaluation.freeze_validation_selection(helpers.packets(p, 'VALIDATION'), p)
    packets = helpers.packets(p, 'TEST')
    for packet in packets:
        if packet['station_code'] == 'DT_0013':
            packet['rows'] = packet['rows'][:7]
            for row in packet['rows']:
                row['predictions']['Ridge-a1'] = row['actual'] + 6
            packet['common_membership_sha256'] = evaluation.common_membership_sha256(packet['rows'])
    report = evaluation.evaluate_test(packets, selector, p)
    campaign = study.register_request(p['station_codes'], inventory_sha256='a' * 64, preparation_policy={})
    identifier = campaign['study_id']; folder = study._folder(identifier)
    lab._write(folder / 'selector.json', selector, immutable=True)
    lab._write(folder / 'report.json', report, immutable=True)
    study.update(identifier, status='EVALUATING', selection_frozen=True,
                 data_complete=True, total_jobs=1, completed_jobs=1, failed_jobs=0,
                 selector_sha256=metrics._hash_file(folder / 'selector.json'))
    return dict(study_id=identifier, folder=folder, protocol=p, report=report, selector=selector)


def publish(value):
    result = metrics.publish_evaluation(value['study_id'], value['report'], value['protocol'])
    study.update(value['study_id'], status='PARTIAL', test_evaluated=True,
                 report_sha256=result['report_sha256'], metrics_manifest_sha256=result['manifest_sha256'])
    return result


def query(value, publication, **changes):
    options = dict(scope='LOCAL', features='UNIVARIATE', lookback_hours=6, target_mode='DIRECT', horizon_days=7)
    return metrics.metrics(value['study_id'], publication['report_sha256'], **{**options, **changes})


def reseal(value):
    value['report']['report_sha256'] = evaluation.digest({k:v for k,v in value['report'].items() if k != 'report_sha256'})
    lab._write(value['folder'] / 'report.json', value['report'])


def test_publish_after_selector_but_http_test_gate_remains_closed(prepared):
    result = metrics.publish_evaluation(prepared['study_id'], prepared['report'], prepared['protocol'])
    assert result['report_sha256'] != result['report_content_sha256']
    with pytest.raises(lab.LabError, match='TEST_NOT_READY'):
        query(prepared, result)
    study.update(prepared['study_id'], status='EVALUATING', selection_frozen=False)
    with pytest.raises(lab.LabError, match='SELECTOR_NOT_FROZEN'):
        metrics.publish_evaluation(prepared['study_id'], prepared['report'], prepared['protocol'])


def test_pending_fit_cannot_publish_a_self_consistent_report(prepared):
    study.update(prepared['study_id'], status='EVALUATING', completed_jobs=0)
    with pytest.raises(lab.LabError, match='ALL_FITS_REQUIRED'):
        metrics.publish_evaluation(prepared['study_id'], prepared['report'], prepared['protocol'])


def test_station_context_count_validation_selection_and_no_raw_values(prepared):
    publication = publish(prepared); result = query(prepared, publication, station_code='DT_0001')
    assert result['schema_version'] == 'long-term-forecast-metrics-1'
    assert result['total_rows'] == 5 and result['returned_rows'] == 5
    assert {row['samples'] for row in result['rows']} == {14}
    assert next(row for row in result['rows'] if row['experiment_key'] == 'Ridge-a1')['validation_selected_configuration'] is True
    assert next(row for row in result['rows'] if row['experiment_key'] == 'Ridge-a10')['validation_selected_configuration'] is False
    assert not any(key in json.dumps(result) for key in ['actual\"', 'predictions\"', 'coefficients', 'token', 'C:/'])
    assert result['markers'] == lab.markers() and result['independent_sample_count'] is None


def test_whole_macro_and_micro_preserve_original_c_evaluator_aggregates(prepared):
    publication = publish(prepared)
    for aggregation in ('MACRO', 'MICRO'):
        result = query(prepared, publication, aggregation=aggregation)
        for row in result['rows']:
            original = next(r for r in prepared['report']['aggregate'] if r['experiment_key'] == row['experiment_key'] and r['horizon_hours'] == 168)
            for key in metrics.METRICS:
                assert row[key] == original[aggregation.lower()][key]
            assert row['samples'] == original['prediction_count'] == 21
            assert row['station_count'] == 2


def test_period_macro_is_equal_source_codes_and_micro_is_weighted_errors(prepared):
    publication = publish(prepared)
    macro = query(prepared, publication, aggregation='MACRO', period='2017-01')
    micro = query(prepared, publication, aggregation='MICRO', period='2017-01')
    a = next(row for row in macro['rows'] if row['experiment_key'] == 'Ridge-a1')
    b = next(row for row in micro['rows'] if row['experiment_key'] == 'Ridge-a1')
    assert a['mae'] == pytest.approx(4) and a['rmse'] == pytest.approx(4)
    assert b['mae'] == pytest.approx((14 * 2 + 7 * 6) / 21)
    assert b['rmse'] == pytest.approx(np.sqrt((14 * 4 + 7 * 36) / 21))
    assert b['skill_vs_persistence'] == pytest.approx(1 - b['rmse'] / 4)
    assert b['r2'] is None and b['r2_reason'] == 'POOLED_VARIANCE_NOT_AVAILABLE_FROM_SUMMARY'
    assert a['samples'] == b['samples'] == 21
    for result, aggregation in ((macro, 'MACRO'), (micro, 'MICRO')):
        assert all(row['horizon_days'] == 7 and row['aggregation'] == aggregation
                   and row['level'] == 'MONTH' and row['period'] == '2017-01'
                   and row['station_code'] is None for row in result['rows'])


def test_baseline_reference_reuse_does_not_claim_another_pooled_multivariate_fit(prepared):
    publication = publish(prepared)
    result = query(prepared, publication, scope='POOLED', features='MULTIVARIATE', lookback_hours=168,
                   target_mode='HARMONIC_RESIDUAL', aggregation='MACRO')
    assert len(result['rows']) == 4
    references = [row for row in result['rows'] if row['role'] == 'REFERENCE']
    assert {r['family'] for r in references} == metrics.BASELINES
    assert all((r['scope'], r['features'], r['lookback_hours'], r['target_mode']) == ('LOCAL', 'UNIVARIATE', 6, 'DIRECT') for r in references)
    assert len([r for r in result['rows'] if r['family'] == 'Persistence']) == 1
    assert result['query']['scope'] == 'POOLED'


def test_empty_valid_period_has_no_made_up_zeros_and_months_are_context_scoped(prepared):
    publication = publish(prepared)
    for aggregation in ('STATION', 'MACRO', 'MICRO'):
        result = query(prepared, publication, period='2019-08', aggregation=aggregation)
        assert result['rows'] == [] and result['total_rows'] == result['returned_rows'] == 0
        assert result['available_months'] == ['2017-01']
    assert query(prepared, publication, horizon_days=30)['available_months'] == ['2017-01', '2017-02']


def test_pagination_is_stable_and_reports_full_filtered_count(prepared):
    publication = publish(prepared)
    all_rows = query(prepared, publication)['rows']
    second = query(prepared, publication, limit=3, offset=3)
    assert second['rows'] == all_rows[3:6] and second['total_rows'] == 10
    assert query(prepared, publication, offset=999)['rows'] == []


@pytest.mark.parametrize('changes', [{'scope':'LOCAL;SELECT'}, {'period':''}, {'period':'2017-13'}, {'limit':201}, {'offset':-1}, {'station_code':'FOREIGN'}])
def test_unknown_source_invalid_scope_period_and_resource_bounds(prepared, changes):
    publication = publish(prepared)
    with pytest.raises(lab.LabError, match='QUERY_INVALID|SOURCE_NOT_IN_EVALUATED_POPULATION'):
        query(prepared, publication, **changes)


def test_wrong_requested_report_hash_and_modified_report_are_rejected(prepared):
    publication = publish(prepared)
    with pytest.raises(lab.LabError, match='REPORT_HASH_MISMATCH'):
        metrics.metrics(prepared['study_id'], 'e' * 64, 'LOCAL', 'UNIVARIATE', 6, 'DIRECT', 7)
    with (prepared['folder'] / 'report.json').open('ab') as stream:
        stream.write(b' ')
    with pytest.raises(lab.LabError, match='FROZEN_EVALUATION_ARTIFACT_CHANGED'):
        query(prepared, publication)


def test_http_does_not_parse_large_report_or_selector_again(prepared, monkeypatch):
    publication = publish(prepared); original = Path.read_bytes
    def guarded(path):
        if path.name in ('report.json', 'selector.json'):
            raise AssertionError('HTTP must not parse the huge evaluation report')
        return original(path)
    monkeypatch.setattr(Path, 'read_bytes', guarded)
    assert query(prepared, publication)['total_rows'] == 10


@pytest.mark.parametrize('alter,error', [
    (lambda report:report.update(protocol_sha256='e' * 64), 'FROZEN_EVALUATION_INVALID'),
    (lambda report:report.update(selector_sha256='e' * 64), 'SELECTOR_BINDING_MISMATCH'),
    (lambda report:report['experiment_metrics'][0].update(station_code='FOREIGN'), 'SOURCE_OR_MODEL_CONTEXT_INVALID'),
    (lambda report:report['experiment_metrics'][0].update(mode='POOLED'), 'SOURCE_OR_MODEL_CONTEXT_INVALID'),
    (lambda report:report['experiment_metrics'][0].update(validation_selected_policy=True), 'VALIDATION_SELECTION_BINDING_MISMATCH'),
    (lambda report:report['calendar_metrics'][0]['metrics'].update(count=1), 'COMMON_BASELINE_POPULATION_MISMATCH'),
    (lambda report:report['calendar_metrics'][0].update(level='MONTH', period='2017'), 'CALENDAR_PERIOD_INVALID'),
    (lambda report:report['aggregate'][0].update(prediction_count=999), 'AGGREGATE_POPULATION_INVALID'),
])
def test_self_consistent_bad_report_cannot_publish_false_context_or_unfair_population(prepared, alter, error):
    alter(prepared['report']); reseal(prepared)
    with pytest.raises(lab.LabError, match=error):
        metrics.publish_evaluation(prepared['study_id'], prepared['report'], prepared['protocol'])


def test_artifact_bytes_are_bound_to_supplied_report_object(prepared):
    with (prepared['folder'] / 'report.json').open('ab') as stream:
        stream.write(b' ')
    with pytest.raises(lab.LabError, match='REPORT_ARTIFACT_HASH_MISMATCH'):
        metrics.publish_evaluation(prepared['study_id'], prepared['report'], prepared['protocol'])


def test_manifest_and_parquet_tampering_are_rejected(prepared):
    publication = publish(prepared); directory = prepared['folder'] / 'evaluation'
    path = directory / 'manifest.json'; envelope = json.loads(path.read_bytes())
    envelope['payload']['files']['aggregate']['rows'] += 1
    path.write_text(json.dumps(envelope), encoding='utf-8')
    with pytest.raises(lab.LabError, match='HASH_MISMATCH'):
        query(prepared, publication)


def test_changed_parquet_cannot_be_queried_under_an_old_publication(prepared):
    publication = publish(prepared); path = prepared['folder'] / 'evaluation' / 'station_period.parquet'
    with path.open('ab') as stream:
        stream.write(b'changed')
    with pytest.raises(lab.LabError, match='PARQUET_HASH_MISMATCH'):
        query(prepared, publication)


def test_streamed_parquet_batches_and_idempotent_publication(prepared, monkeypatch):
    monkeypatch.setattr(metrics, 'BATCH_SIZE', 2)
    publication = publish(prepared)
    file = prepared['folder'] / 'evaluation' / 'station_period.parquet'
    assert pq.ParquetFile(file).metadata.num_row_groups > 2
    assert not {'actual', 'predictions', 'coefficients', 'source_path'}.intersection(pq.ParquetFile(file).schema.names)
    before = metrics._hash_file(file)
    assert metrics.publish_evaluation(prepared['study_id'], prepared['report'], prepared['protocol']) == publication
    assert metrics._hash_file(file) == before
