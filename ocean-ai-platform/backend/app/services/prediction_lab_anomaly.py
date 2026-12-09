"""Exploratory actual-data anomaly scores; no invented NORMAL labels or accuracy.

The training split alone fits preprocessing/detectors; a declared VALIDATION
quantile supplies a development alert threshold. TEST never sets that threshold.
"""
from pathlib import Path
import json,time
import numpy as np
from app.services import prediction_lab as lab

MODELS=('IsolationForest','OneClassSVM')
POLICY='UNLABELED_TRAIN_FIT_VALIDATION_Q99_THRESHOLD_OFFLINE_TEST_CANDIDATES_V1'

def _cached(path):
 packet=lab._read(path)
 for descriptor in packet['artifacts'].values():
  target=Path(path).parent/descriptor['name']
  if lab._hash(target)!=descriptor['sha256']:raise lab.LabError('ANOMALY_ARTIFACT_CHANGED')
 if lab.digest({k:v for k,v in packet.items() if k!='report_sha256'})!=packet['report_sha256']:
  raise lab.LabError('ANOMALY_REPORT_CHANGED')
 return packet

def run(lab_id,token,run_id,expected_run_sha256,model_ids=None):
 from app.ml.prediction_adapters import fit_anomaly_model,score_anomalies,save_model,load_model,FORMAT
 ids=model_ids if model_ids is not None else list(MODELS)
 if not isinstance(ids,list) or not 1<=len(ids)<=2 or len(set(ids))!=len(ids) or any(model not in MODELS for model in ids):raise lab.LabError('ANOMALY_MODEL_SELECTION_INVALID',422)
 ids=sorted(ids)
 with lab._LOCK:
  session=lab._session(lab_id,token)
  if run_id not in session['runs']:raise lab.LabError('LAB_RUN_SCOPE_MISMATCH')
  result=lab._verify_result(lab_id,run_id,verify_sources=True)
  if lab.digest(result)!=expected_run_sha256:raise lab.LabError('ANOMALY_RUN_SELECTION_STALE')
  folder=lab._path(lab_id,run_id)
  request_id=lab.digest(dict(run_sha256=expected_run_sha256,model_ids=ids,policy=POLICY,adapter_version=FORMAT))[:24]
  report_path=folder/('anomaly-'+request_id+'.json')
  if report_path.exists():return _cached(report_path)
  snapshot=json.loads((folder/'dataset.json').read_bytes())
  examples=snapshot['membership'];splits=snapshot['splits'];metadata=result['dataset']
  x=np.asarray([row['x'] for row in examples],dtype=float)
  train,validation,test=(np.asarray(splits[name],dtype=int) for name in ('TRAIN','VALIDATION','TEST'))
  candidates=[];blocked=[];artifacts={};scores={}
  for method in ids:
   try:
    config=dict(lookback_steps=result['selection']['lookback_steps'],observation_dimensions=len(metadata['components']),device='cpu',seed=20261209)
    started=time.perf_counter();fitted=fit_anomaly_model(method,x[train],config)
    validation_scores=np.asarray(score_anomalies(fitted,x[validation]),dtype=float).reshape(-1)
    test_scores=np.asarray(score_anomalies(fitted,x[test]),dtype=float).reshape(-1)
    if len(validation_scores)!=len(validation) or len(test_scores)!=len(test) or not np.isfinite(validation_scores).all() or not np.isfinite(test_scores).all():raise ValueError('Anomaly score output differs from fixed membership')
    threshold=float(np.quantile(validation_scores,.99));flagged=test_scores>threshold
    name='anomaly-'+request_id+'-'+method.lower()+'.artifact';descriptor=save_model(fitted,folder/name)
    sha=lab._hash(folder/name)
    reloaded=load_model(folder/name,expected_sha256=sha)
    if not np.allclose(score_anomalies(reloaded,x[test]).reshape(-1),test_scores,rtol=1e-10,atol=1e-10):raise ValueError('Anomaly artifact replay differs from frozen TEST scores')
    artifacts[method]=dict(name=name,sha256=sha)
    scores[method]=test_scores
    candidates.append(dict(model_id=method,artifact_sha256=sha,train_count=len(train),calibration_count=len(validation),test_count=len(test),threshold=threshold,threshold_source='VALIDATION_99TH_PERCENTILE',threshold_probability=False,alert_count=int(flagged.sum()),fit_and_score_seconds=time.perf_counter()-started,fit_summary=fitted.fit_summary,runtime=fitted.runtime))
   except Exception as error:
    blocked.append(dict(model_id=method,reason=str(error)[:400],error_type=type(error).__name__))
  rows=[];selected=result['evaluation']['selected_model_id'];predictions=json.loads((folder/'test-predictions.json').read_bytes())['predictions'][selected]
  for pos,index in enumerate(test):
   example=examples[int(index)]
   row_scores={candidate['model_id']:dict(score=float(scores[candidate['model_id']][pos]),threshold=candidate['threshold'],candidate=bool(scores[candidate['model_id']][pos]>candidate['threshold'])) for candidate in candidates}
   actual=np.asarray(example['y']);predicted=np.asarray(predictions[pos])
   rows.append(dict(origin_pair_id=example['pair_id'],origin_time=example['origin_time'],target_times=example['target_times'],feature_row_ids=example['feature_row_ids'],source_target_row_ids=example['target_row_ids'],scores=row_scores,residual=(predicted-actual).tolist(),residual_model_id=selected,assessment='REVIEW_CANDIDATE' if any(value['candidate'] for value in row_scores.values()) else 'NO_DEVELOPMENT_ALERT'))
  # Existing Evidence Fusion intentionally demands exact physical/UTC/availability
  # scope. Unknown source facts are returned as missing requirements, never forged.
  fusion=dict(status='BLOCKED',reason='EXACT_PHYSICAL_SENSOR_UNIT_OFFSET_AND_EVIDENCE_AVAILABILITY_REQUIRED',source_snapshot_sha256=metadata['snapshot_sha256'],same_origin_and_target_provenance_preserved=True,
       categories={'AI':'DEVELOPMENT_ANOMALY_SCORES_AND_FORECAST_RESIDUALS','RULE':'NO_BOUND_APPROVED_RULE_RESULT','METADATA':'UNRESOLVED_PHYSICAL_FACTS','OPERATION':'NO_SCOPE_BOUND_OPERATION_EVIDENCE','RAG':'NO_SCOPE_BOUND_DOCUMENT_EVIDENCE'},recommendation_score=None,definitive_qc=False,sensor_fault_cause=None)
  packet=dict(schema_version='prediction-lab-anomaly-1',lab_id=lab_id,run_id=run_id,report_id='anomaly-'+request_id,run_sha256=expected_run_sha256,snapshot_sha256=metadata['snapshot_sha256'],policy=POLICY,normal_training_assumed=False,ground_truth_available=False,
       evaluation={'status':'NOT_EVALUATED','precision':None,'recall':None,'f1':None,'reason':'VERIFIED_INDEPENDENT_ANOMALY_LABELS_NOT_BOUND'},threshold_basis='EXPLORATORY_VALIDATION_QUANTILE_NOT_OPERATIONAL_ACCEPTANCE',
       candidates=candidates,blocked=blocked,rows=rows,total_rows=len(rows),alert_count=sum(row['assessment']=='REVIEW_CANDIDATE' for row in rows),artifacts=artifacts,evidence_fusion=fusion,markers=lab.markers())
  packet['report_sha256']=lab.digest(packet)
  lab._save(report_path,packet)
  return packet
