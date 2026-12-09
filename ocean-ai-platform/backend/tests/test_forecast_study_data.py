"""Isolated native-clock fixtures; no source-lake, model or operational DB access."""
from datetime import datetime,timedelta
import copy,gzip,hashlib,json
import numpy as np
import pytest
from app.services import forecast_study_data as study


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def prepared(tmp_path,monkeypatch):
 source=tmp_path/'fixture-source.json';source.write_text('{"fixture_only":true}')
 manifest=tmp_path/'manifest.json';manifest.write_text(json.dumps({'sha256':sha(source)}))
 descriptor=dict(path=str(source),sha256=sha(source),bytes=source.stat().st_size,manifest_path=str(manifest),manifest_sha256=sha(manifest))
 choices=[]
 for station in ['TEST_A','TEST_B','TEST_C']:
  for month in ['2025-01','2025-04','2025-07','2025-10']:
   identity=dict(source='GR_OBS_ST',station=station,item='TIDE_LEVEL_VEGA',grain={'depth_step':None,'depth_from':None,'depth_to':None},month=month)
   choices.append(dict(**identity,choice_id=study._digest(identity),kind='TIDE',unit=None,clock_basis='NATIVE_SOURCE_CLOCK_UNVERIFIED_TIMEZONE',physical_sensor_id=None))
 selected=choices[0];start=datetime(2025,1,1)
 rows=[dict(row_id='fixture-'+str(i),observed_at_native=(start+timedelta(minutes=i)).isoformat(),value=float(i*.01),source_refs=[dict(sha256=descriptor['sha256'],locator='fixture-row='+str(i))]) for i in range(31*1440)]
 packet=dict(choice=selected,files=[descriptor],rows=rows,catalog_sha256='a'*64)
 calls=[]
 monkeypatch.setattr(study.source,'catalog',lambda month:dict(choices=[c for c in choices if c['month']==month],catalog_sha256='a'*64))
 def load(*args,**kwargs):calls.append(1);return copy.deepcopy(packet)
 monkeypatch.setattr(study.source,'load_series',load)
 root=tmp_path/'private-cache';spec=study.freeze_spec(root,study.make_spec(choices))
 return dict(root=root,spec=spec,choices=choices,choice=selected,packet=packet,source=source,manifest=manifest,calls=calls,start=start)


def test_plan_is_immutable_and_preserves_unapproved_facts(prepared):
 f=prepared;s=f['spec']
 assert len(s['cohorts'])==12 and s['year']==2025
 assert s['lookback_steps']==144 and s['input_spacing_seconds']==600 and s['history_span_minutes']==1430
 assert s['origin_stride_minutes']==10 and s['expected_native_cadence_seconds']==60
 assert s['performance_evaluated_at_freeze'] is False and s['physical_sensor_continuity_confirmed'] is False
 assert s['production_eligible'] is False and s['source_approved'] is False
 assert study.freeze_spec(f['root'],s)==s
 changed=copy.deepcopy(s);changed['origin_stride_minutes']=30
 with pytest.raises(ValueError,match='FIXED_SCHEMA'):study.freeze_spec(f['root'],changed)
 # A new explicit configuration is a new immutable spec, not an overwrite.
 altered=study.freeze_spec(f['root'],study.make_spec(f['choices'],origin_stride_minutes=30))
 assert altered['spec_sha256']!=s['spec_sha256']


def test_sparse_inputs_preserve_exact_native_target_clock_and_all_target_splits(prepared):
 f=prepared;d=study.build_windows(f['packet'],f['spec'],f['choice']['choice_id']);m=d['metadata']
 assert m['availability_status']=='READY' and m['target_native_cadence_seconds']==60 and m['input_spacing_seconds']==600
 assert d['x'].shape[1]==144 and d['y'].shape[1]==10
 assert m['split_counts']=={'TRAIN':2016,'VALIDATION':432,'TEST':576}
 source=d['source_rows'];horizons=f['spec']['horizons_minutes']
 for row in d['membership'][::71]:
  origin=study._native(row['origin_time']);feature=[source[i] for i in row['feature_indices']]
  clocks=[study._native(r['observed_at_native']) for r in feature]
  assert clocks[-1]==origin and (origin-clocks[0]).total_seconds()==1430*60
  assert all((b-a).total_seconds()==600 for a,b in zip(clocks,clocks[1:]))
  assert [study._native(t)-origin for t in row['target_times']]==[timedelta(minutes=h) for h in horizons]
  assert all(study._native(t)<=origin for t in row['seasonal_times'])
  i=d['membership'].index(row)
  np.testing.assert_array_equal(d['x'][i],[r['value'] for r in feature])
  np.testing.assert_array_equal(d['y'][i],[source[j]['value'] for j in row['target_indices']])
  if row['split']=='TRAIN':assert max(map(study._native,row['target_times']))<datetime(2025,1,19)
  if row['split']=='VALIDATION':assert origin>=datetime(2025,1,19) and max(map(study._native,row['target_times']))<datetime(2025,1,25)
  if row['split']=='TEST':assert origin>=datetime(2025,1,25)


def test_origin_stride_changes_origins_and_keeps_input_spacing(prepared):
 f=prepared;a=study.build_windows(f['packet'],f['spec'],f['choice']['choice_id'])
 s=study.freeze_spec(f['root'],study.make_spec(f['choices'],origin_stride_minutes=30));b=study.build_windows(f['packet'],s,f['choice']['choice_id'])
 assert len(a['membership'])==3*len(b['membership'])
 assert set(r['origin_time'] for r in b['membership'])<=set(r['origin_time'] for r in a['membership'])
 assert b['x'].shape[1]==a['x'].shape[1]==144
 assert b['metadata']['input_spacing_seconds']==a['metadata']['input_spacing_seconds']==600


def test_gap_policy_is_explicit_and_duplicate_clocks_are_all_excluded(prepared):
 f=prepared;packet=copy.deepcopy(f['packet']);i=19*1440+2
 packet['rows'].append(copy.deepcopy(packet['rows'][i]));packet['rows'][i+100]['value']=None
 strict=study.build_windows(packet,f['spec'],f['choice']['choice_id'])
 exact_spec=study.freeze_spec(f['root'],study.make_spec(f['choices'],forecast_gap_policy='EXACT_TARGETS_ONLY'))
 exact=study.build_windows(packet,exact_spec,f['choice']['choice_id'])
 assert strict['metadata']['exclusions']['duplicate_clock_rows']==2
 assert strict['metadata']['exclusions']['missing_or_nonfinite_value']==1
 assert strict['metadata']['exclusions']['forecast_interval_gap_excluded']>0
 assert len(strict['membership'])<len(exact['membership'])
 assert any(r['native_gap_before_max_target'] for r in exact['membership'])
 assert all(not r['native_gap_before_max_target'] for r in strict['membership'])
 assert all('fixture-'+str(i)!=row['row_id'] for row in strict['source_rows'])


def test_cadence_and_train_windows_do_not_fit_on_test_clock_distribution(prepared):
 f=prepared;a=study.build_windows(f['packet'],f['spec'],f['choice']['choice_id']);packet=copy.deepcopy(f['packet'])
 for row in packet['rows'][26*1440:27*1440:2]:
  extra=copy.deepcopy(row);extra['row_id']+='-test-extra';extra['observed_at_native']=(study._native(row['observed_at_native'])+timedelta(seconds=20)).isoformat();packet['rows'].append(extra)
 b=study.build_windows(packet,f['spec'],f['choice']['choice_id'])
 assert a['metadata']['cadence_seconds']==b['metadata']['cadence_seconds']==60
 np.testing.assert_array_equal(a['x'][a['splits']['TRAIN']],b['x'][b['splits']['TRAIN']])
 np.testing.assert_array_equal(a['y'][a['splits']['TRAIN']],b['y'][b['splits']['TRAIN']])


def test_cache_npz_lineage_and_source_hash_are_verified(prepared):
 f=prepared;d=study.prepare_window(f['spec'],f['choice']['choice_id'],f['root']);again=study.prepare_window(f['spec'],f['choice']['choice_id'],f['root'])
 assert len(f['calls'])==1 and d['files']['dataset_sha256']==again['files']['dataset_sha256']
 assert sha(__import__('pathlib').Path(d['files']['arrays']['path']))==d['files']['arrays']['sha256']
 with np.load(d['files']['arrays']['path'],allow_pickle=False) as saved:np.testing.assert_array_equal(saved['x'],d['x'])
 lineage=json.loads(__import__('pathlib').Path(d['files']['lineage']['path']).read_bytes())
 assert lineage['membership']==d['membership'] and lineage['metadata']['performance_evaluated'] is False
 f['source'].write_text('changed')
 with pytest.raises(ValueError,match='SOURCE_OR_MANIFEST_CHANGED'):study.prepare_window(f['spec'],f['choice']['choice_id'],f['root'])


def test_cache_corruption_and_changed_catalog_are_rejected(prepared):
 f=prepared;d=study.prepare_window(f['spec'],f['choice']['choice_id'],f['root'])
 path=__import__('pathlib').Path(d['files']['source_cache']['path']);obj=json.loads(gzip.decompress(path.read_bytes()));obj['packet']['rows'][0]['value']+=99
 path.write_bytes(gzip.compress(json.dumps(obj).encode(),mtime=0))
 with pytest.raises(ValueError,match='CACHE_HASH_MISMATCH'):study.prepare_window(f['spec'],f['choice']['choice_id'],f['root'])
 f['choices'][0]['held_rows']=123
 # Restore a distinct catalog object: the frozen spec should remain unchanged.
 f['spec']['cohorts'][0]['choice']=copy.deepcopy(f['spec']['cohorts'][0]['choice']);f['choices'][0]['item']='TIDE_LEVEL_LASER'
 with pytest.raises(ValueError):study.prepare_window(f['spec'],f['choice']['choice_id'],f['root'])


def test_28_day_month_has_explicit_positive_72hour_test_window(prepared):
 f=prepared;choices=copy.deepcopy(f['choices'])
 for c in choices:
  if c['month']=='2025-01':c['month']='2025-02';c['choice_id']=study._digest({k:c[k] for k in ('source','station','item','grain','month')})
 s=study.freeze_spec(f['root'],study.make_spec(choices));choice=choices[0];packet=copy.deepcopy(f['packet']);packet['choice']=choice
 for i,row in enumerate(packet['rows']):row['observed_at_native']=(datetime(2025,2,1)+timedelta(minutes=i)).isoformat()
 d=study.build_windows(packet,s,choice['choice_id'])
 assert d['metadata']['split_counts']['TEST']==144 and d['metadata']['availability_status']=='READY'


def test_insufficient_test_is_recorded_without_training_or_fabricated_examples(prepared):
 f=prepared;packet=copy.deepcopy(f['packet']);packet['rows']=[r for r in packet['rows'] if study._native(r['observed_at_native'])<datetime(2025,1,27)]
 d=study.build_windows(packet,f['spec'],f['choice']['choice_id'])
 assert d['metadata']['split_counts']['TEST']==0 and d['metadata']['availability_status']=='INSUFFICIENT_TEST'
 assert d['metadata']['performance_evaluated'] is False


def test_plan_rejects_old_test_year_and_channel_code_substitution(prepared):
 f=prepared;changed=copy.deepcopy(f['choices']);changed[0]['month']='2026-07'
 with pytest.raises(ValueError,match='2025'):study.make_spec(changed)
 changed=copy.deepcopy(f['choices']);changed[0]['item']='TIDE_LEVEL_LASER'
 with pytest.raises(ValueError,match='MUST_REMAIN_EXACT'):study.make_spec(changed)
 with pytest.raises(ValueError,match='NATIVE_GRID'):study.make_spec(f['choices'],input_spacing_seconds=601)


def test_feature_resource_bound_is_checked_before_allocating_big_arrays(prepared,monkeypatch):
 f=prepared;monkeypatch.setitem(study.LIMITS,'max_feature_values',100)
 with pytest.raises(ValueError,match='FEATURE_MATRIX_BOUND'):study.build_windows(f['packet'],f['spec'],f['choice']['choice_id'])
