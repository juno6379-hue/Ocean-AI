import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {context,choice,run,release,comparison,prediction,anomaly,hash,historyPacket} from './prediction-lab-fixtures.mjs';
const lab=await import(compile(resolve(frontend,'data/predictionLab.ts'))),client=await import(compile(resolve(frontend,'api/client.ts')));
const applied=()=>lab.applyLabDraft(lab.draftForChoice(choice,'2026-07-09 15:41:20'),context());

test('New statistical and Transformer presets follow server availability and keep the shared split contract',()=>{
 const catalogue=context();catalogue.methods.push(...['ARIMA','SARIMAX','TFT','iTransformer'].map(id=>({id,status:'AVAILABLE',task:'FORECASTING'})),{id:'SeasonalNaive',status:'UNAVAILABLE',task:'FORECASTING'});
 const ids=lab.extensionModelPreset(catalogue);assert.deepEqual(ids,['Persistence','Ridge','ARIMA','SARIMAX','TFT','iTransformer']);
 const draft={...lab.draftForChoice(choice,'2026-07-09 15:41:20'),model_ids:ids};const config=lab.applyLabDraft(draft,catalogue);
 assert.deepEqual(config.model_ids,ids);assert.equal(config.end,'2026-07-09 15:41:20');assert.match(lab.extensionModelNotes.TFT,/미래 실측/);assert.match(lab.extensionModelNotes.iTransformer,/토큰 1개/);
 catalogue.methods.find(method=>method.id==='TFT').status='BLOCKED';assert.equal(lab.extensionModelPreset(catalogue).includes('TFT'),false);assert.throws(()=>lab.applyLabDraft(draft,catalogue),/후보 모델/);
});

test('Prediction lab retains native clock literals and atomically fixes chronological partitions within an inherited cutoff',()=>{
 assert.equal(lab.nativeLiteral('2026-07-01T00:00'),'2026-07-01 00:00:00');assert.equal(lab.validNative('2026-07-09T15:41:20+09:00'),false);assert.equal(lab.validNative('2026-02-30 00:00:00'),false);
 const draft=lab.draftForChoice(choice,'2026-07-09 15:41:20'),config=lab.applyLabDraft(draft,context());
 assert.equal(config.end,'2026-07-09 15:41:20');assert.equal(config.month,'2026-07');assert.ok(config.start<config.train_end&&config.train_end<config.validation_end&&config.validation_end<config.end);assert.deepEqual(config.model_ids,['Persistence','Ridge','HistGradientBoosting']);assert.deepEqual(config.parameters,{});assert.equal('parameters_json' in config,false);
 const before=structuredClone(draft);assert.throws(()=>lab.applyLabDraft({...draft,train_end:draft.end},context()),/TRAIN/);assert.deepEqual(draft,before);
 assert.throws(()=>lab.applyLabDraft({...draft,model_ids:['PatchTST']},context()),/후보 모델/);assert.throws(()=>lab.applyLabDraft({...draft,device:'GPU'},context()),/실행 장치/);assert.throws(()=>lab.applyLabDraft({...draft,horizons_minutes:[9]},context()),/예측 지평/);assert.throws(()=>lab.applyLabDraft({...draft,parameters_json:'{"unknown":{}}'},context()),/선택한 모델/);
});

test('Prediction namespace omits operational Authorization, cookies, redirects, URL tokens and storage',async()=>{
 const requests=[];client.setOperatorToken('fixture-operator-token');globalThis.fetch=async(url,init)=>{requests.push({url,init});return json({ok:true});};
 try{await lab.predictionLabRequest('/context?month=2026-07');await lab.predictionLabRequest('/sessions/plab-fixture/runs',{token:'prediction-lab-only-secret',body:{fixture:true}});for(const {url,init}of requests){assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.cache,'no-store');assert.equal(init.redirect,'error');assert.equal(init.referrerPolicy,'no-referrer');assert.equal(url.includes('secret'),false);}assert.equal(new Headers(requests[1].init.headers).get('X-Prediction-Lab-Token'),'prediction-lab-only-secret');await assert.rejects(()=>lab.predictionLabRequest('/sessions/plab-fixture/runs?lab_token=secret'),/경로/);await assert.rejects(()=>lab.predictionLabRequest('/../model-registry'),/경로/);assert.equal(requests.length,2);}finally{client.clearOperatorToken();}
});

test('Actual catalogue and successful jobs reject sample markers, substituted scope and TEST-based selection',()=>{
 assert.equal(lab.readLabContext(context()).choices.length,2);assert.throws(()=>lab.readLabContext({...context(),markers:{...context().markers,is_sample:true}}),/계약/);
 const config=applied(),job=run(config);assert.equal(lab.readLabRun(job,job.run_id,config),job);assert.throws(()=>lab.readLabRun({...job,selection:{...job.selection,start:'2026-07-02 00:00:00'}},job.run_id,config),/시간창/);assert.throws(()=>lab.readLabRun({...job,evaluation:{...job.evaluation,selection_scope:'TEST'}},job.run_id),/VALIDATION/);assert.throws(()=>lab.readLabRun({...job,dataset:{...job.dataset,snapshot_sha256:'missing'}},job.run_id),/데이터셋/);
});

test('Strict comparison verifies exact native horizon, TEST membership, artifact, signed error and unique paired targets',()=>{
 const job=run(applied()),deployment=release(job),result=comparison(job,deployment);assert.equal(lab.readLabComparison(result,job,deployment),result);
 for(const invalid of [{...result,snapshot_sha256:hash('0')},{...result,artifact_sha256:hash('0')},{...result,rows:[...result.rows,...result.rows]},{...result,rows:result.rows.map(row=>({...row,error:[0]}))},{...result,rows:result.rows.map(row=>({...row,horizon_minutes:10}))}])assert.throws(()=>lab.readLabComparison(invalid,job,deployment));
 assert.match(lab.labCSV(result.rows),/horizon_minutes/);assert.match(lab.labCSV(result.rows),/21\.123456/);assert.match(lab.labCSV(result.rows),/21\.38/);
});

test('Future prediction never converts absent actual values into zero or calculated performance',()=>{
 const job=run(applied()),deployment=release(job),result=prediction(job,deployment);assert.equal(lab.readLabPrediction(result,job,deployment),result);
 assert.throws(()=>lab.readLabPrediction({...result,rows:result.rows.map(row=>({...row,actual:[0],error:[0]}))},job,deployment),/실측이 없는/);
 assert.throws(()=>lab.readLabPrediction({...result,rows:result.rows.map(row=>({...row,origin_time:job.selection.end}))},job,deployment));
 const csv=lab.labCSV(result.rows);assert.match(csv,/"false"/);assert.ok(csv.endsWith('"","21","21.123456",""'));
});

test('Conditional vector and anomaly reports retain missing physical facts and unavailable accuracy or fusion score',()=>{
 const catalog=context(),current=catalog.choices[1],draft=lab.draftForChoice(current,'2026-07-09 15:41:20');assert.equal(lab.applyLabDraft({...draft,current_encoding:'RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL'},catalog).current_encoding,'RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL');
 assert.throws(()=>lab.applyLabDraft({...lab.draftForChoice(choice),current_encoding:'RAW_POLAR_NUMERIC_DEGREES_CONDITIONAL'},catalog),/벡터/);
 const job=run(applied()),report=anomaly(job);assert.equal(lab.readLabAnomaly(report,job),report);assert.throws(()=>lab.readLabAnomaly({...report,evaluation:{...report.evaluation,precision:1}},job),/평가/);assert.throws(()=>lab.readLabAnomaly({...report,evidence_fusion:{...report.evidence_fusion,recommendation_score:.8}},job),/Fusion/);
});

test('Preserved global history is readable metadata and cannot supply a session capability or unverified success',()=>{
 const job=run(applied()),packet=historyPacket(job,release(job));assert.equal(lab.readLabHistory(packet),packet);
 assert.throws(()=>lab.readLabHistory({...packet,runs:packet.runs.map(row=>({...row,lab_token:'forbidden-capability'}))}),/쓰기 권한/);
 assert.throws(()=>lab.readLabHistory({...packet,runs:packet.runs.map(row=>({...row,integrity:'INVALID'}))}),/검증되지 않은/);
 const interrupted={...packet.runs[0],run_id:'run-interrupted',status:'INTERRUPTED',integrity:'NOT_COMPLETED',invalid_reason:'WORKER_INTERRUPTED'};
 assert.equal(lab.readLabHistory({...packet,runs:[...packet.runs,interrupted],returned_rows:2}).runs.length,2);
 assert.throws(()=>lab.readLabHistory({...packet,runs:[{...interrupted,integrity:'VERIFIED'}],returned_rows:1}),/검증되지 않은/);
});
