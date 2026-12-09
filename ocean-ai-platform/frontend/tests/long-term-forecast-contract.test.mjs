// Isolated synthetic state contracts. No forecast scores or live source data.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
import {markers} from './prediction-lab-fixtures.mjs';
const read=await import(compile(resolve(frontend,'data/longTermForecast.ts')));
const id='long-study-0123456789abcdef0123';
function fixture(){return {schema_version:'long-term-forecast-campaign-1',study_id:id,
 request_sha256:'a'.repeat(64),markers,source:'ACTUAL',status:'PREPARING_DATA',data_complete:false,
 request:{minimum_training_years:10,horizons_days:[7,14,30],lookback_hours:[6,12,24,48,72,168],
 families:read.longTermFamilies,scopes:['LOCAL','POOLED'],feature_sets:['UNIVARIATE','MULTIVARIATE'],
 stations:['DT_0001','DT_0013'],simulated_included:false,production_approved:false,
 operational_writes:0,test_reselection:false,selection_split:'VALIDATION_ONLY'},
 stations:[{station_code:'DT_0001',readiness_status:'PENDING',reason_codes:['PENDING_SOURCE_SCAN']}]};}
test('A preparation request does not imply trained models, completed source checks, or scores',()=>{
 const value=fixture();assert.equal(read.readLongTermStudy(value,id),value);
 assert.equal(read.longTermStatus(value.status),'전체 원천 검증 중');
 assert.equal('report' in value,false);
 for(const mutate of [v=>v.status='SUCCEEDED',v=>v.data_complete=true,v=>v.request.minimum_training_years=3,
  v=>v.request.lookback_hours=[168],v=>v.request.scopes=['LOCAL'],v=>v.request.test_reselection=true]){
  const wrong=structuredClone(value);mutate(wrong);assert.throws(()=>read.readLongTermStudy(wrong,id));
 }
});
test('All-station publication rejects unknown codes, duplicate stations and incomplete completion evidence',()=>{
 for(const mutate of [v=>v.stations[0].station_code='FOREIGN',v=>v.stations.push(v.stations[0]),
  v=>v.markers.production_eligible=true,v=>v.study_id='long-study-foreign']){
  const wrong=fixture();mutate(wrong);assert.throws(()=>read.readLongTermStudy(wrong,id));
 }
 assert.throws(()=>read.readLongTermList({schema_version:'long-term-forecast-campaign-1',markers,studies:[{study_id:id,status:'SUCCESS_WITHOUT_PROOF'}]}));
});
