"""Scores and calibration use fixed actual-like fixture membership, never fake truth."""
import json
import numpy as np
import pytest
from test_prediction_lab import fixture_source,completed
from app.services import prediction_lab as lab,prediction_lab_anomaly as analysis
from app.ml.prediction_adapters import load_model,score_anomalies

def test_anomaly_scores_replay_and_validation_only_threshold_with_no_accuracy_claim(fixture_source):
 sid,token,run=completed(fixture_source)
 result=analysis.run(sid,token,run['run_id'],run['run_sha256'])
 assert len(result['candidates'])==2 and result['blocked']==[]
 assert result['normal_training_assumed'] is result['ground_truth_available'] is False
 assert result['evaluation']['status']=='NOT_EVALUATED'
 assert result['evaluation']['precision'] is None and result['evidence_fusion']['recommendation_score'] is None
 assert result['evidence_fusion']['status']=='BLOCKED'
 snapshot=json.loads(lab._path(sid,run['run_id'],'dataset.json').read_bytes())
 x=np.asarray([row['x'] for row in snapshot['membership']],dtype=float)
 validation=np.asarray(snapshot['splits']['VALIDATION'],dtype=int)
 for candidate in result['candidates']:
  descriptor=result['artifacts'][candidate['model_id']]
  model=load_model(lab._path(sid,run['run_id'],descriptor['name']),expected_sha256=descriptor['sha256'])
  score=score_anomalies(model,x[validation]).reshape(-1)
  assert candidate['threshold']==pytest.approx(float(np.quantile(score,.99)))
  assert candidate['train_count']==len(snapshot['splits']['TRAIN'])
 assert analysis.run(sid,token,run['run_id'],run['run_sha256'])==result
 assert all(row['source_target_row_ids'] and row['feature_row_ids'] for row in result['rows'])

def test_anomaly_stale_run_and_wrong_token_cannot_create_artifacts(fixture_source):
 sid,token,run=completed(fixture_source)
 folder=lab._path(sid,run['run_id']);before=set(folder.iterdir())
 with pytest.raises(lab.LabError):analysis.run(sid,token,run['run_id'],'f'*64)
 with pytest.raises(lab.LabError):analysis.run(sid,'wrong-token',run['run_id'],run['run_sha256'])
 with pytest.raises(lab.LabError):analysis.run(sid,token,run['run_id'],run['run_sha256'],['Ridge'])
 assert set(folder.iterdir())==before

def test_anomaly_artifact_mutation_invalidates_cached_report(fixture_source):
 sid,token,run=completed(fixture_source)
 result=analysis.run(sid,token,run['run_id'],run['run_sha256'],['IsolationForest'])
 descriptor=result['artifacts']['IsolationForest'];path=lab._path(sid,run['run_id'],descriptor['name'])
 path.write_bytes(path.read_bytes()+b'changed')
 with pytest.raises(lab.LabError,match='ANOMALY_ARTIFACT_CHANGED'):
  analysis.run(sid,token,run['run_id'],run['run_sha256'],['IsolationForest'])
