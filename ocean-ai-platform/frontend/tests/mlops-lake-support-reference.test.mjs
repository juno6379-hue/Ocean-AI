import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';

const win=new Window({url:'http://localhost/'});
for(const name of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','KeyboardEvent','Event','MutationObserver','FormData'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
globalThis.getComputedStyle=win.getComputedStyle.bind(win);
win.HTMLElement.prototype.scrollIntoView=()=>{};
win.HTMLElement.prototype.getBoundingClientRect=()=>new win.DOMRect(0,0,500,250);
globalThis.ResizeObserver=class{constructor(callback){this.callback=callback;}observe(target){this.callback([{target,contentRect:target.getBoundingClientRect()}]);}unobserve(){}disconnect(){}};
globalThis.requestAnimationFrame=callback=>setTimeout(()=>callback(performance.now()),0);globalThis.cancelAnimationFrame=clearTimeout;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const {MemoryRouter,useLocation}=await import('react-router-dom');
const Lake=(await import(compile(resolve(frontend,'pages/DataLake.tsx')))).default;
const MLOps=(await import(compile(resolve(frontend,'pages/MLOps.tsx')))).default;
const Support=(await import(compile(resolve(frontend,'pages/OperationsSupport.tsx')))).default;
const Forecast=(await import(compile(resolve(frontend,'pages/Forecasting.tsx')))).LegacyTideBaseline;
const Alerts=(await import(compile(resolve(frontend,'pages/Alerts.tsx')))).default;
const {forecastReference}=await import(compile(resolve(frontend,'data/forecastReference.ts')));
const client=await import(compile(resolve(frontend,'api/client.ts'))),originalGet=client.apiClient.get,originalPost=client.apiClient.post;
let root,container,route,gets,posts;
function Capture(){route=useLocation();return null;}
const packet={verified_monthly_files:99,monthly_groups:[{source:'GD_OBS_BU',files:33,rows:100},{source:'GD_OBS_VBU',files:33,rows:200},{source:'GR_OBS_ST',files:33,rows:300}],conversion:{state:'COMPLETE'},validation:{baseline_files:6149,new_monthly_verified_files:99,at:'isolated'},document_extraction:{completed:2560,total:2560,state:'TEST'},approval_status:'UNAPPROVED'};
const mapping={enabled:true,mapping_version:'OPS-MDC-MAP-2.0',auto_approved_contracts:3,registered_bindings:745445,variables:[],first_timestamp_utc:'2026-07-08T06:42:00Z',last_timestamp_utc:'2026-07-09T06:41:00Z'};
function fixture(){return {actor:{user_id:'fixture-reviewer',role:'reviewer'},pending:[],respond(url,config={}){
 const path=new URL(url,'http://localhost').pathname;
 if(path.endsWith('/foundation/summary'))return packet;
 if(path.endsWith('/foundation/review-receipt'))throw new Error('Technical receipt omitted from this closed fixture');
 if(path.endsWith('/auto-mapping/status'))return mapping;
 if(path==='/api/mlops/readiness')return {counts:{models:0,datasets:0,approved_datasets:0},operational_model_count:0,blockers:[],models:[]};
 if(path==='/api/data-lake/summary')return {partitions:1,rows:1000,missing:0};
 if(path==='/api/stations')return [{station_id:'DT_FIXTURE',station_name:'격리 관측소'}];
 if(path==='/api/lake/summary')return {source:config.params.source,from_month:config.params.from_month,to_month:config.params.to_month,snapshot:'fixture',stations:[]};
 if(path==='/api/mlops/summary')return {models:[],counts:{VALIDATING:0,RETRAIN_REQUIRED:0},total:0,readiness:{counts:{models:0,datasets:0,approved_datasets:0},operational_model_count:0,blockers:[],models:[]}};
 if(path==='/api/mlops/retrain-history')return {history:[]};
 if(path==='/api/mlops/adapters')return {rows:[],task_keys:0,code_implementations:0};
 if(path==='/api/approvals/pending')return {approvals:structuredClone(this.pending)};
 if(path==='/api/session')return this.actor;
 if(path==='/api/runtime')return {is_demo:false,mdc_sync_enabled:false};
 if(path==='/api/test-auto/results')return {results:[]};
 if(path==='/api/forecasting/models')return {models:[]};
 if(path==='/api/service-monitoring/overview')return {services:[{id:'api',name:'데이터 API',state:'RESPONDING',basis:'격리 응답'}],checked_at:'2026-12-07T00:00:00Z'};
 return {};
 }};}
async function flush(){await act(async()=>{await new Promise(resolve=>setTimeout(resolve,20));});}
async function mount(Component,entry,source=fixture()){
 gets=[];posts=[];
 globalThis.fetch=async(url,init={})=>{gets.push(String(url));assert.equal(init.method||'GET','GET');return json({detail:'Closed fixture'},404);};
 client.apiClient.get=async(url,config={})=>{gets.push(String(url));return {data:source.respond(String(url),config)};};
 client.apiClient.post=async(url,body)=>{posts.push({url,body});return {data:source.post?await source.post(url,body):{}};};
 container=document.createElement('div');document.body.append(container);root=createRoot(container);
 await act(async()=>{root.render(React.createElement(MemoryRouter,{initialEntries:[entry]},React.createElement(Capture),React.createElement(Component)));});await flush();await flush();
}
async function dispose(){await act(async()=>root?.unmount());container?.remove();root=null;client.apiClient.get=originalGet;client.apiClient.post=originalPost;await win.happyDOM.cancelAsync();}
async function change(node,value){assert.ok(node);await act(async()=>{Object.getOwnPropertyDescriptor(node.tagName==='TEXTAREA'?win.HTMLTextAreaElement.prototype:node.tagName==='SELECT'?win.HTMLSelectElement.prototype:win.HTMLInputElement.prototype,'value').set.call(node,value);node.dispatchEvent(new Event('input',{bubbles:true}));node.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}
async function click(node){assert.ok(node);await act(async()=>node.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();}

test('Data Lake reference panels use actual independent registries and catalog selection clears stale station/item',async()=>{
 try{await mount(Lake,'/data-lake?q=gr&source=GD_OBS_BU&from=2026-07&to=2026-07&station=OLD&item=OLD');
  assert.equal(container.querySelector('h1').textContent,'Data Lake & AI 계획');
  assert.match(container.querySelector('.ocean-kpi-grid').textContent,/745,445/);assert.match(container.querySelector('.ocean-kpi-grid').textContent,/6,248/);
  assert.equal(container.querySelector('.lake-pipeline-stage').getAttribute('href'),'#lake-source-query');
  assert.equal(container.querySelector('.lake-reference-bottom .ocean-table tbody').children.length,1);
  const button=[...container.querySelectorAll('button')].find(node=>node.textContent==='Parquet 보기');await click(button);
  const q=new URLSearchParams(route.search);assert.equal(q.get('source'),'GR_OBS_ST');assert.equal(q.has('station'),false);assert.equal(q.has('item'),false);assert.equal(posts.length,0);
 }finally{await dispose();}
});

test('MLOps prioritizes lifecycle/registry and only opens existing gated execution tools on request',async()=>{
 try{await mount(MLOps,'/mlops?q=coast');
  assert.equal(container.querySelector('h1').textContent,'모델 관리 (MLOps)');
  const panel=container.querySelector('#mlops-execution');assert.equal(panel.open,false);
  assert.ok(container.querySelector('.mlops-lifecycle-registry').compareDocumentPosition(panel)&Node.DOCUMENT_POSITION_FOLLOWING);
  await click([...container.querySelectorAll('button')].find(node=>node.textContent.includes('학습·등록 검토')));assert.equal(panel.open,true);
  await change(container.querySelector('[aria-label="모델명·항목·버전 검색"]'),'온도');assert.equal(new URLSearchParams(route.search).get('q'),'온도');assert.equal(posts.length,0);
 }finally{await dispose();}
});

test('Historical default months do not leak into a newly chosen monthly raw source',async()=>{
 try{await mount(Lake,'/data-lake?source=HISTORICAL_RECONCILED');
  const buttons=[...container.querySelectorAll('button')].filter(node=>node.textContent==='Parquet 보기');await click(buttons.at(-1));
  const params=new URLSearchParams(route.search);assert.equal(params.get('source'),'GR_OBS_ST');assert.equal(params.has('from'),false);assert.equal(params.has('to'),false);
  assert.equal(container.querySelector('.lake-raw-workspace input[type="month"]').value,'2026-07');
 }finally{await dispose();}
});

test('MLOps type filter uses exact API metadata and keeps unregistered types distinct from descriptive guesses',async()=>{
 const source=fixture(),respond=source.respond.bind(source);
 source.respond=(url,config)=>new URL(url,'http://localhost').pathname==='/api/mlops/summary'?{models:[{model_id:'1',name:'Actual type',version:'v1',target:'WATER_TEMP',status:'VALIDATING',model_type:'IsolationForest'},{model_id:'2',name:'Legacy model',version:'v2',target:'SALINITY',status:'ARCHIVED',model_type:null,description:'LSTM model'}],counts:{VALIDATING:1,ARCHIVED:1},total:2,readiness:{counts:{models:2,datasets:0,approved_datasets:0},operational_model_count:0,blockers:[],models:[]}}:respond(url,config);
 try{await mount(MLOps,'/mlops',source);const select=container.querySelector('[aria-label="모델 유형"]');
  assert.deepEqual([...select.options].map(row=>row.value),['','IsolationForest','__UNREGISTERED__']);
  await change(select,'__UNREGISTERED__');const rows=container.querySelectorAll('.mlops-registry-panel tbody tr');assert.equal(rows.length,1);assert.match(rows[0].textContent,/Legacy model/);assert.doesNotMatch(rows[0].textContent,/IsolationForest/);assert.match(container.querySelector('.mlops-kpis').textContent,/등록 모델 버전2/);
 }finally{await dispose();}
});

test('Operations Support filters real linked sections and performs only read requests at entry',async()=>{
 try{await mount(Support,'/operations-support?q=조위&as_of_day=2026-07-09&as_of_time=15%3A41%3A20');
  assert.equal(container.querySelectorAll('.operations-support-row').length,1);assert.equal(container.querySelector('.operations-support-row').getAttribute('aria-label'),'조위 예측 · 기준선');
  assert.ok([...container.querySelectorAll('a')].some(node=>node.getAttribute('href')?.includes('/forecasting?as_of_day=2026-07-09')));assert.equal(posts.length,0);assert.doesNotMatch(container.textContent,/96\.2%|48 명/);
 }finally{await dispose();}
});

function baseline(body){const anchor='2026-07-09T06:40:00Z';return {station_id:body.station_id,model_version:'FIXTURE',method:'PERSISTENCE_BASELINE',trained_model:false,status:'BASELINE',approval_required:true,data_mode:'ACTUAL',simulated_included:false,as_of_utc:body.as_of_utc||null,source_observation:{value_standard:100.25,standard_unit:'cm',observed_at_utc:anchor,clock_basis:'MATCHED_RAW_UTC',source_system:'GR_OBS_ST',final_qc_approved:false},predictions:Array.from({length:body.horizon_hours},(_,index)=>({horizon_hour:index+1,predicted_value:100.25,timestamp_utc:new Date(Date.parse(anchor)+(index+1)*3600000).toISOString().slice(0,-1),predicted_at_utc:new Date(Date.parse(anchor)+(index+1)*3600000).toISOString()}))};}

test('Forecasting blocks an inherited native cutoff until UTC is explicit and plots only the matching baseline',async()=>{
 const source=fixture();source.post=(_url,body)=>baseline(body);
 try{await mount(Forecast,'/forecasting?station=DT_FIXTURE&as_of_day=2026-07-09&as_of_time=15%3A41%3A20',source);
  let run=[...container.querySelectorAll('button')].find(node=>node.textContent.includes('기준선 실행'));assert.equal(run.disabled,true);assert.equal(posts.length,0);
  await change(container.querySelector('[aria-label="조위 예측 UTC 기준시각"]'),'2026-07-09T06:41:20');run=[...container.querySelectorAll('button')].find(node=>node.textContent.includes('기준선 실행'));assert.equal(run.disabled,false);await click(run);
  assert.equal(posts.length,1);assert.equal(posts[0].body.as_of_utc,'2026-07-09T06:41:20.000Z');assert.equal(container.querySelectorAll('.forecast-line').length,1);assert.match(container.textContent,/100\.25/);
 }finally{await dispose();}
});

test('Baseline DTO rejects foreign/future or shifted hourly clock authority',()=>{
 const request={station_id:'DT_FIXTURE',horizon_hours:2,as_of_utc:'2026-07-09T06:41:20Z'},good=baseline(request);assert.equal(forecastReference(good,request).predictions.length,2);
 for(const change of [p=>p.source_observation.observed_at_utc='2026-07-10T06:40:00Z',p=>p.predictions[1].predicted_at_utc=p.predictions[0].predicted_at_utc,p=>p.trained_model=true,p=>p.station_id='FOREIGN',p=>p.source_observation.source_system='MDC_SIMULATED',p=>p.data_mode='SAMPLE']){const bad=structuredClone(good);change(bad);assert.throws(()=>forecastReference(bad,request));}
});

test('Approval controls require reviewer identity and deliberate comment; double click submits one real target',async()=>{
 const source=fixture();source.actor={user_id:'fixture-op',role:'operator'};source.pending=[{target_type:'REPORT',target_id:'fixture-report',status:'REVIEW',data:{title:'격리 보고서'}}];
 try{await mount(Alerts,'/alerts',source);assert.ok([...container.querySelectorAll('.approval-actions button')].every(button=>button.disabled));assert.equal(posts.length,0);}finally{await dispose();}
 source.actor={user_id:'fixture-reviewer',role:'reviewer'};let complete;source.post=()=>new Promise(resolve=>{complete=()=>{source.pending=[];resolve({status:'APPROVED'});};});
 try{await mount(Alerts,'/alerts',source);const textarea=container.querySelector('textarea');assert.equal(textarea.disabled,false);await change(textarea,'원문과 검토 범위를 확인했습니다.');const approve=container.querySelector('.approval-actions button');
  await act(async()=>{approve.dispatchEvent(new MouseEvent('click',{bubbles:true}));approve.dispatchEvent(new MouseEvent('click',{bubbles:true}));});assert.equal(posts.length,1);assert.equal(posts[0].body.target_id,'fixture-report');assert.equal(posts[0].body.comment,'원문과 검토 범위를 확인했습니다.');await act(async()=>complete());await flush();assert.match(container.textContent,/기록이 저장됐습니다/);
 }finally{await dispose();}
});
