import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend} from './qc-sample-workspace-runtime.mjs';
import {fixture,listing,comparison,id,hash} from './forecast-study-fixtures.mjs';
const read=await import(compile(resolve(frontend,'data/forecastStudy.ts')));

test('Study contract accepts actual-shaped running and frozen reports without confusing inner and outer hashes',()=>{
 assert.equal(read.readStudyList(listing()).length,1);for(const status of ['RUNNING','SUCCEEDED'])assert.equal(read.readStudyDetail(fixture(status),id).status,status);
 const packet=fixture();assert.notEqual(packet.report_sha256,packet.report.report_sha256);assert.notEqual(packet.selector_sha256,packet.selector.selector_sha256);assert.equal(read.readStudyDetail(packet,id),packet);
 assert.throws(()=>read.readStudyDetail({...packet,study_id:'foreign'},id),/연구 ID/);assert.throws(()=>read.readStudyDetail({...packet,lab_token:'secret'},id),/연구 ID/);assert.throws(()=>read.readStudyDetail({...packet,report:{...packet.report,test_winner_reselected:true}},id),/TEST 보고서/);
});

test('Macro and local family selectors reject cross-scope data and TEST-driven winner substitution',()=>{
 const packet=fixture(),first=packet.report.cohort_metrics[0];assert.equal(read.localStudyCell(packet,first.cohort_id,1).selected_local_policy.model_id,'Ridge-a1');
 assert.equal(read.selectedStudyModels(packet,first.cohort_id,60)[0].model_id,'Ridge-a10');
 const changed=structuredClone(packet);changed.report.cohort_metrics[0].selected_local_policy.model_id='LSTM';assert.throws(()=>read.readStudyDetail(changed,id),/Validation 선정/);
 const wrong=structuredClone(packet);wrong.report.macro_per_horizon[0].cohort_count=3;assert.throws(()=>read.readStudyDetail(wrong,id),/Macro/);
});

test('Epoch count does not create a convergence claim or turn a budget stop into a completed model',()=>{
 const candidates=fixture().cohorts[0].candidates;
 assert.equal(read.trainingAssessment(candidates.find(row=>row.model_id==='LSTM').training_summary).state,'PLATEAU');
 assert.equal(read.trainingAssessment(candidates.find(row=>row.model_id==='iTransformer').training_summary).state,'MAX_EPOCHS');
 assert.equal(read.trainingAssessment({actual_epochs:300,stop_reason:'BUDGET_STOP',converged:true}).state,'BUDGET_STOP');
 assert.equal(read.trainingAssessment({actual_epochs:300}).state,'UNCONFIRMED');
});

test('Paired study comparison binds report artifact, cohort, exact native horizon, TEST boundary and all frozen models',()=>{
 const study=read.readStudyDetail(fixture(),id),cohort=study.cohorts[0].cohort_id,packet=comparison(study,cohort,60);
 assert.equal(read.readStudyComparison(packet,study,cohort,60),packet);
 for(const mutate of [value=>value.report_sha256=study.report.report_sha256,value=>value.cohort_id='other',value=>value.rows[0].predictions['Ridge-a10']=null,value=>value.rows[0].predictions.Persistence=4,value=>value.rows[0].target_time='2025-01-21 02:00:00',value=>value.rows[0].origin_time='2025-01-18 00:00:00',value=>value.rows.push(value.rows[0])]){const wrong=structuredClone(packet);mutate(wrong);assert.throws(()=>read.readStudyComparison(wrong,study,cohort,60));}
 const csv=read.studyComparisonCSV(packet);assert.match(csv,/Ridge-a10_prediction_minus_actual/);assert.match(csv,/21\.38/);assert.match(csv,/21\.123456/);assert.equal(csv.includes('lab_token'),false);
 assert.throws(()=>read.readStudyComparison({...packet,report_sha256:hash('0')},study,cohort,60));
});
