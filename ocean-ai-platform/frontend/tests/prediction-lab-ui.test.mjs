import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {context,run,release,comparison,prediction,anomaly,session,markers,historyPacket} from './prediction-lab-fixtures.mjs';

const win=new Window({url:'http://localhost/forecasting'});
for(const name of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client'),{MemoryRouter}=await import('react-router-dom');
const Page=(await import(compile(resolve(frontend,'pages/Forecasting.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
let root,container,requests,state,hook;
const entry='/forecasting?source=GR_OBS_ST&station=DT_0001&item=TIDE_LEVEL_VEGA&from=2026-07&as_of_day=2026-07-09&as_of_time=15%3A41%3A20';
async function flush(){await act(async()=>{await new Promise(resolve=>setTimeout(resolve,10));});}
async function mount(transform){requests=[];state={revision:1,job:null,active:null,releases:[]};hook=transform;
 globalThis.fetch=async(input,init={})=>{const url=new URL(String(input),'http://localhost'),request={url,init,body:init.body?JSON.parse(init.body):undefined};requests.push(request);assert.ok(url.pathname.startsWith('/api/prediction-lab/'),'No operational or legacy baseline API is allowed');assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.redirect,'error');if(!url.pathname.endsWith('/context')&&!url.pathname.endsWith('/sessions')&&!url.pathname.endsWith('/history'))assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);
  const respond=()=>{if(url.pathname.endsWith('/history'))return json(historyPacket(state.job,state.active));if(url.pathname.endsWith('/context')){const value=context();if(url.searchParams.get('month')==='2026-06'){value.month='2026-06';value.choices=[];}return json(value);}if(url.pathname.endsWith('/sessions'))return json({...session,session_revision:state.revision});if(url.pathname.endsWith('/runs')&&init.method==='POST'){state.job=run(request.body);state.revision++;return json({...state.job,status:'QUEUED',stage:'QUEUED',progress:0,session_revision:state.revision});}if(url.pathname.endsWith('/runs'))return json({runs:state.job?[state.job]:[],session_revision:state.revision,markers});if(url.pathname.endsWith('/deploy')){assert.equal(request.body.expected_run_sha256,state.job.run_sha256);const selected=request.body.model_id||state.job.evaluation.selected_model_id;assert.equal(request.body.expected_artifact_sha256,state.job.evaluation.candidates.find(candidate=>candidate.model_id===selected).artifact_sha256);if(state.active&&state.active.selected_model_id!==selected)assert.equal(request.body.expected_release_sha256,state.active.release_sha256);state.active=release(state.job,selected);if(!state.releases.some(entry=>entry.release_id===state.active.release_id))state.releases.push(state.active);return json(state.active);}if(url.pathname.endsWith('/compare'))return json(comparison(state.job,state.active,request.body.model_id||state.active.selected_model_id));if(url.pathname.endsWith('/predict'))return json(prediction(state.job,state.active));if(url.pathname.endsWith('/rollback')){assert.equal(request.body.expected_release_sha256,state.active.release_sha256);const old=state.active;state.active=state.releases.find(entry=>entry.release_id===request.body.target_release_id);assert.ok(state.active);return json({...state.active,rolled_back_from:old.release_id});}if(url.pathname.endsWith('/anomaly'))return json(anomaly(state.job));if(/\/runs\/run-fixture$/.test(url.pathname))return json({...state.job,...(state.active?{release:state.active,release_history:state.releases}:{}),session_revision:state.revision});throw new Error('Unknown isolated lab request '+url.pathname);};return hook?hook(request,respond):respond();};
 client.setOperatorToken('isolated-operational-token-must-not-leak');container=document.createElement('div');document.body.append(container);root=createRoot(container);await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:[entry]},React.createElement(Page))));await flush();await flush();}
async function dispose(){if(root)await act(async()=>root.unmount());container?.remove();root=null;client.clearOperatorToken();await win.happyDOM.cancelAsync();}
const labelled=label=>container.querySelector(`[aria-label="${label}"]`);
const button=text=>[...container.querySelectorAll('button')].find(node=>node.textContent.trim()===text);
async function click(node){assert.ok(node,'Expected button');await act(async()=>node.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();await flush();}
async function change(node,value){assert.ok(node,'Expected input');await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node),'value').set.call(node,value);node.dispatchEvent(new Event('input',{bubbles:true}));node.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}
async function train(){await click(button('조건 적용'));assert.equal(button('실제 학습·평가 시작').disabled,false);await click(button('실제 학습·평가 시작'));await flush();}

test('Extension models render as selectable candidates and the preset reaches the actual training request',async()=>{
 try{
  await mount((request,respond)=>{if(request.url.pathname.endsWith('/context')){const packet=context();packet.methods.push(...['ARIMA','SARIMAX','TFT','iTransformer','SeasonalNaive'].map(id=>({id,status:'AVAILABLE',task:'FORECASTING',library:'fixture-contract'})));return json(packet);}return respond();});
  for(const id of ['ARIMA','SARIMAX','TFT','iTransformer'])assert.equal(labelled('후보 모델 '+id).disabled,false);
  await change(labelled('모델별 추가 설정 JSON'),'{"HistGradientBoosting":{"max_iter":10}}');
  await click(button('신규 4종 + 기준모델 선택'));assert.equal(labelled('모델별 추가 설정 JSON').value,'{}');
  await change(labelled('모델별 추가 설정 JSON'),'{"TFT":{"n_heads":4}}');
  await change(labelled('신경망 Epoch'),'3');await click(button('해수유동'));await click(button('조위'));
  assert.equal(labelled('후보 모델 TFT').checked,true);assert.equal(labelled('신경망 Epoch').value,'3');assert.equal(labelled('모델별 추가 설정 JSON').value,'{"TFT":{"n_heads":4}}');
  for(const id of ['ARIMA','SARIMAX','TFT','iTransformer','SeasonalNaive'])assert.equal(labelled('후보 모델 '+id).checked,true);
  assert.equal(labelled('후보 모델 HistGradientBoosting').checked,false);assert.match(container.textContent,/미래 실측은 제외/);assert.match(container.textContent,/다변량·공간 분석 효과/);
  await train();const request=requests.find(request=>request.init.method==='POST'&&request.url.pathname.endsWith('/runs'));
  assert.deepEqual(request.body.model_ids,['Persistence','SeasonalNaive','Ridge','ARIMA','SARIMAX','TFT','iTransformer']);assert.deepEqual(request.body.parameters,{TFT:{n_heads:4}});assert.equal(request.body.end,'2026-07-09 15:41:20');
 }finally{await dispose();}
});

test('A worker interruption remains visible without hiding other verified history rows',async()=>{
 const saved=run({start:'2026-07-01 00:00:00',end:'2026-07-09 15:41:20',train_end:'2026-07-05 00:00:00',validation_end:'2026-07-07 00:00:00',horizons_minutes:[60],choice_id:context().choices[0].choice_id});
 try{await mount((request,respond)=>{if(!request.url.pathname.endsWith('/history'))return respond();const packet=historyPacket(saved,release(saved));packet.runs.push({...packet.runs[0],run_id:'run-interrupted',status:'INTERRUPTED',integrity:'NOT_COMPLETED',invalid_reason:'WORKER_INTERRUPTED'});packet.returned_rows=packet.runs.length;return json(packet);});
  const panel=container.querySelector('.plab-server-history');assert.match(panel.textContent,/작업 중단/);assert.match(panel.textContent,/WORKER_INTERRUPTED/);assert.match(panel.textContent,/VERIFIED/);assert.equal(container.querySelector('[role="alert"]'),null);
 }finally{await dispose();}
});

test('Pending history reads show loading and reserve empty text for a verified empty response',async()=>{
 let unblock;
 try{await mount((request,respond)=>request.url.pathname.endsWith('/history')?new Promise(resolve=>{unblock=()=>resolve(json({schema_version:'prediction-lab-history-1',runs:[],returned_rows:0,limit:50,markers}));}):respond());
  const panel=container.querySelector('.plab-server-history');assert.match(panel.textContent,/이력을 확인하고 있습니다/);assert.doesNotMatch(panel.textContent,/이력이 아직 없습니다/);
  await act(async()=>unblock());await flush();assert.match(panel.textContent,/이력이 아직 없습니다/);assert.doesNotMatch(panel.textContent,/이력을 확인하고 있습니다/);
 }finally{await dispose();}
});

test('Integrated prediction lab uses actual scope and an atomic cutoff, shows blocked models and never mounts the legacy baseline',async()=>{
 try{await mount();assert.match(container.textContent,/해양 예측 모델 실험실/);assert.equal(requests.length,2);assert.equal(requests[0].url.searchParams.get('month'),'2026-07');assert.equal(labelled('TEST 종료 · 제외').value,'2026-07-09T15:41:20');assert.equal(button('실제 학습·평가 시작').disabled,true);assert.equal(labelled('후보 모델 PatchTST').disabled,true);assert.equal(labelled('후보 모델 IsolationForest').disabled,true);assert.match(container.textContent,/Spatial topology/);assert.equal([...labelled('학습 실행 장치').options].find(option=>option.value==='GPU').disabled,true);
  await change(labelled('TEST 종료 · 제외'),'2026-07-10T00:00:00');await click(button('조건 적용'));assert.match(container.textContent,/기준시각 이후 자료/);assert.equal(requests.length,2);
  await change(labelled('TEST 종료 · 제외'),'2026-07-09T15:41:20');await click(button('조건 적용'));assert.equal(button('실제 학습·평가 시작').disabled,false);
  await change(labelled('Lookback 단계'),'24');assert.equal(button('실제 학습·평가 시작').disabled,true);assert.match(container.textContent,/화면 변경 조건 미적용/);assert.equal(requests.length,2);
 }finally{await dispose();}
});

test('Actual train, validation ranking, challenger deployment, rollback, separate future prediction and anomaly score work in one guarded namespace',async()=>{
 try{await mount();await click(labelled('예측 지평 10분'));await train();assert.equal(state.job.selection.month,'2026-07');assert.deepEqual(state.job.selection.horizons_minutes,[10,60]);assert.equal(state.job.selection.end,'2026-07-09 15:41:20');assert.deepEqual(state.job.selection.model_ids,['Persistence','Ridge','HistGradientBoosting']);assert.equal(state.job.selection.device,'CPU');
  const rows=container.querySelectorAll('.plab-evaluation tbody tr');assert.match(rows[0].textContent,/ridge-alpha-1/,'Validation must rank Ridge before the lower TEST-error challenger');assert.match(rows[1].textContent,/hgb/);assert.match(container.textContent,/0.4/);
  await click(button('선택 후보 시험 배포'));assert.equal(state.active.selected_model_id,'ridge-alpha-1');await click(button('고정 TEST 실측·예측 비교'));assert.equal(labelled('비교 예측 지평').value,'10');assert.equal(container.querySelectorAll('.plab-comparison-table tbody tr').length,1);assert.match(container.querySelector('.plab-comparison-table tbody').textContent,/21\.38/);assert.match(container.querySelector('.plab-comparison-table tbody').textContent,/21\.123456/);await change(labelled('비교 예측 지평'),'60');assert.match(container.querySelector('.plab-comparison-table tbody').textContent,/60분/);
  await change(labelled('시험 배포 후보'),'hgb');await click(button('선택 후보 시험 배포'));assert.equal(state.active.selected_model_id,'hgb');await click([...container.querySelectorAll('button')].find(node=>node.textContent.includes('release-champion 복귀')));assert.equal(state.active.selected_model_id,'ridge-alpha-1');
  await click(button('배포 모델 미래 예측'));assert.equal(labelled('비교 결과 모드').value,'FORECAST');assert.match(container.textContent,/성능 지표를 계산하지 않습니다/);const cells=container.querySelectorAll('.plab-comparison-table tbody tr:first-child td');assert.equal(cells[3].textContent,'—');assert.equal(cells[6].textContent,'—');assert.ok(container.querySelectorAll('.plab-chart svg circle').length>0,'One-point future forecasts need visible markers');
  await click(button('실제 자료 이상탐지 점수 계산'));assert.match(container.textContent,/Precision·Recall·F1을 평가하지 않습니다/);assert.match(container.querySelector('.plab-anomaly').textContent,/IsolationForest/);assert.match(container.textContent,/Recommendation score는 계산하지 않습니다/);
  assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);assert.equal(container.textContent.includes(session.lab_token),false);assert.equal(requests.some(request=>request.url.toString().includes(session.lab_token)),false);
 }finally{await dispose();}
});

test('Same-tick double submit creates one worker job, and a mismatched source response cannot enable deployment',async()=>{
 try{await mount((request,respond)=>{const response=respond();if(/\/runs\/run-fixture$/.test(request.url.pathname))return response.then?response:json({...state.job,selection:{...state.job.selection,choice_id:'foreign-source'}});return response;});await click(button('조건 적용'));await act(async()=>{const start=button('실제 학습·평가 시작');start.dispatchEvent(new MouseEvent('click',{bubbles:true}));start.dispatchEvent(new MouseEvent('click',{bubbles:true}));});await flush();await flush();assert.equal(requests.filter(request=>request.init.method==='POST'&&request.url.pathname.endsWith('/runs')).length,1);assert.match(container.textContent,/원천·조건이 요청과 다릅니다/);assert.equal(button('선택 후보 시험 배포'),undefined);
 }finally{await dispose();}
});

test('Late responses from an aborted scope do not replace a new month or expose the old run',async()=>{
 let unblock,seen=false;try{await mount((request,respond)=>{if(request.init.method==='POST'&&request.url.pathname.endsWith('/runs')){seen=true;return new Promise(resolve=>{unblock=()=>resolve(respond());});}return respond();});await click(button('조건 적용'));await click(button('실제 학습·평가 시작'));assert.equal(seen,true);await change(labelled('실험 원천 기준월'),'2026-06');assert.match(container.textContent,/현재 검증 가능한 실제 원천 조합이 없습니다/);await act(async()=>unblock());await flush();assert.equal(container.textContent.includes('run-fixture'),false);assert.equal(button('선택 후보 시험 배포'),undefined);assert.equal(requests.filter(request=>/\/runs\/run-fixture$/.test(request.url.pathname)).length,0);
 }finally{await dispose();}
});

test('A fresh memory session shows preserved verified server results without gaining another session deployment capability',async()=>{
 const saved=run({start:'2026-07-01 00:00:00',end:'2026-07-09 15:41:20',train_end:'2026-07-05 00:00:00',validation_end:'2026-07-07 00:00:00',horizons_minutes:[60],choice_id:context().choices[0].choice_id});
 try{await mount((request,respond)=>request.url.pathname.endsWith('/history')?json(historyPacket(saved,release(saved))):respond());const panel=container.querySelector('.plab-server-history');assert.match(panel.textContent,/ridge-alpha-1/);assert.match(panel.textContent,/VERIFIED/);assert.match(panel.textContent,/읽기 전용/);assert.equal(button('선택 후보 시험 배포'),undefined);assert.equal(requests.some(request=>request.init.method==='POST'),false);assert.equal(new Headers(requests.find(request=>request.url.pathname.endsWith('/history')).init.headers).has('X-Prediction-Lab-Token'),false);assert.equal(container.textContent.includes(session.lab_token),false);
 }finally{await dispose();}
});
