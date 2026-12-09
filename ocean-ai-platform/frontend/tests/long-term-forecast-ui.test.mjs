// Isolated synthetic comparison responses exercise UI and request boundaries.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {markers,session as baseSession} from './prediction-lab-fixtures.mjs';
const session={...baseSession,lab_id:'plab-'+'e'.repeat(32)};
const win=new Window({url:'http://localhost/forecasting?workspace=long-term'});
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[key]=key==='window'?win:win[key];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const Page=(await import(compile(resolve(frontend,'components/LongTermForecastComparison.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
const id='long-study-0123456789abcdef0123',hash='a'.repeat(64);
function study(){return {schema_version:'long-term-forecast-campaign-1',source:'ACTUAL',markers,status:'PREPARING_DATA',request_sha256:hash,stations:[],data_complete:false,request:{minimum_training_years:10,horizons_days:[7,14,30],lookback_hours:[6,12,24,48,72,168],families:['Persistence','SeasonalNaive','Harmonic','Ridge','HistGradientBoosting','XGBoost','LightGBM','LSTM','GRU','TCN','PatchTST','iTransformer'],scopes:['LOCAL','POOLED'],feature_sets:['UNIVARIATE','MULTIVARIATE'],stations:['DT_0001'],simulated_included:false,production_approved:false,operational_writes:0,test_reselection:false,selection_split:'VALIDATION_ONLY'},study_id:id,comparison_index_sha256:hash,selection_frozen:false,
 comparison_views:[7,14].map((h,i)=>({view_id:String(i+1).repeat(20),file_sha256:String(i+2).repeat(64),
 split:'VALIDATION',station_code:'DT_0001',scope:'LOCAL',features:'UNIVARIATE',lookback_hours:6,
 target_mode:'DIRECT',horizon_days:h,rows:2,models:[{experiment_key:'persistence',family:'Persistence'},
 {experiment_key:'ridge',family:'Ridge',config_id:'Ridge-a1'}]}))};}
function packet(s,body){const v=s.comparison_views.find(v=>v.view_id===body.view_id);return {
 schema_version:'long-term-forecast-comparison-1',study_id:id,index_sha256:s.comparison_index_sha256,
 file_sha256:v.file_sha256,...v,models:v.models.filter(m=>body.experiment_keys.includes(m.experiment_key)).map(m=>({...m,metrics:{mae:.5,rmse:.5,bias:.5,skill_vs_persistence:.2,rows:2,basis:'FULL_VIEW_COMMON_POPULATION'}})),
 unit:null,clock_basis:'NATIVE_HOUR_AGGREGATION_END_LABEL',markers,total_rows:2,offset:0,returned_rows:2,
 rows:[0,1].map(i=>{const origin=`2016-02-0${i+1} 00:00:00`;return {pair_id:'isolated-'+i,origin_time:origin,target_time:new Date(Date.parse(origin.replace(' ','T')+'Z')+v.horizon_days*86400000).toISOString().slice(0,19).replace('T',' '),actual:21.125+i,predictions:Object.fromEntries(body.experiment_keys.map(k=>[k,k==='ridge'?21.625+i:20+i]))};})};}
let root,container,requests,s;
async function flush(){await act(async()=>{await new Promise(r=>setTimeout(r,10));});}
async function mount(value=study(),hook){s=value;requests=[];client.setOperatorToken('must-not-leak');globalThis.fetch=async(input,init={})=>{const url=new URL(String(input),'http://localhost');const body=JSON.parse(init.body||'{}');requests.push({url,init,body});assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.cache,'no-store');const respond=()=>{if(url.pathname.endsWith('/sessions'))return json(session);if(url.pathname.endsWith('/close')){assert.equal(init.method,'POST');assert.equal(init.keepalive,true);assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);assert.deepEqual(body,{expected_session_revision:session.session_revision});return json({status:'CLOSED'});}return json(packet(s,body));};return hook?hook({url,init,body},respond):respond();};container=document.createElement('div');document.body.append(container);root=createRoot(container);await act(async()=>root.render(React.createElement(Page,{study:s})));await flush();await flush();}
async function dispose(){await act(async()=>root?.unmount());root=null;container?.remove();client.clearOperatorToken();await win.happyDOM.cancelAsync();}
async function click(text){const button=[...container.querySelectorAll('button')].find(b=>b.textContent.trim()===text);assert.ok(button);await act(async()=>button.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();await flush();}
async function change(label,value){const node=container.querySelector(`[aria-label="${label}"]`);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node),'value').set.call(node,value);node.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('Untrained campaign does not draw made-up prediction curves or request a session',async()=>{
 try{await mount({...study(),comparison_views:[]});assert.match(container.textContent,/첫 모델의 실제 Validation/);assert.equal(container.querySelectorAll('svg[role="img"]').length,0);assert.equal(requests.length,0);}finally{await dispose();}
});
test('A user action draws actual/predicted and residual curves, reports the same population and keeps TEST gated',async()=>{
 try{await mount();assert.equal(requests.length,0);assert.equal(container.querySelector('option[value="TEST"]').disabled,true);
 await click('선택 모델 실측 비교');assert.equal(requests.filter(r=>r.url.pathname.endsWith('/sessions')).length,1);
 assert.equal(requests.at(-1).body.expected_index_sha256,hash);assert.equal(new Headers(requests.at(-1).init.headers).get('X-Prediction-Lab-Token'),session.lab_token);
 assert.equal(container.querySelectorAll('svg[role="img"]').length,2);assert.match(container.textContent,/21\.125/);assert.match(container.textContent,/21\.625/);assert.match(container.textContent,/잔차/);assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);assert.equal(container.textContent.includes(session.lab_token),false);
 await change('장기 그래프 예측시간','14');assert.equal(container.querySelectorAll('svg[role="img"]').length,0);await click('선택 모델 실측 비교');assert.equal(requests.filter(r=>r.url.pathname.endsWith('/sessions')).length,1);assert.equal(requests.at(-1).body.view_id,'2'.repeat(20));assert.match(container.textContent,/14일 후/);
 }finally{await dispose();}
});
test('A mismatched forecast response cannot draw a graph',async()=>{
 try{await mount(study(),(req,respond)=>req.url.pathname.endsWith('/compare')?json({...packet(s,req.body),station_code:'FOREIGN'}):respond());await click('선택 모델 실측 비교');assert.match(container.textContent,/비교 범위/);assert.equal(container.querySelectorAll('svg[role="img"]').length,0);}finally{await dispose();}
});

test('Concurrent training publications refresh the fixed comparison snapshot before retrying',async()=>{
 let posts=0;const fresh={...study(),comparison_index_sha256:'b'.repeat(64)};
 try{await mount(study(),(req,respond)=>{
  if(req.url.pathname.endsWith('/long-term-studies/'+id))return json(fresh);
  if(req.url.pathname.endsWith('/compare')){posts++;if(posts===1)return json({detail:{code:'LONG_STUDY_COMPARISON_INDEX_CHANGED'}},409);assert.equal(req.body.expected_index_sha256,fresh.comparison_index_sha256);return json(packet(fresh,req.body));}
  return respond();
 });await click('선택 모델 실측 비교');assert.equal(posts,2);assert.equal(container.querySelectorAll('svg[role="img"]').length,2);assert.equal(container.querySelector('[role="alert"]'),null);}
 finally{await dispose();}
});

test('Missing daily origins are gaps in actual/prediction curves and residuals retain an explicit zero reference',async()=>{
 try{await mount(study(),(req,respond)=>{
  if(!req.url.pathname.endsWith('/compare'))return respond();
  const value=packet(s,req.body);value.rows[1].origin_time='2016-02-03 00:00:00';value.rows[1].target_time='2016-02-10 00:00:00';return json(value);
 });await click('선택 모델 실측 비교');
 const actualPath=container.querySelector('svg[role="img"] path').getAttribute('d');
 assert.equal((actualPath.match(/M/g)||[]).length,2);assert.equal(actualPath.includes('L'),false);
 assert.match(container.textContent,/오차 0 기준/);
 }finally{await dispose();}
});

test('Long-term comparison releases a late-created empty session after unmount without querying a model',async()=>{
 let releaseCreate;
 try{await mount(study(),(request,respond)=>request.url.pathname.endsWith('/sessions')?new Promise(resolve=>{releaseCreate=()=>resolve(respond());}):respond());await click('선택 모델 실측 비교');assert.equal(requests[0].init.signal,undefined);await dispose();await act(async()=>releaseCreate());await flush();assert.equal(requests.filter(request=>request.url.pathname.endsWith('/compare')).length,0);assert.equal(requests.filter(request=>request.url.pathname.endsWith('/close')).length,1);
 }finally{if(root)await dispose();}
});

test('Long-term comparison releases its reused capability once and StrictMode owns a fresh lifecycle',async()=>{
 try{await mount();await act(async()=>root.render(React.createElement(React.StrictMode,null,React.createElement(Page,{study:s}))));await flush();await click('선택 모델 실측 비교');await change('장기 그래프 예측시간','14');await click('선택 모델 실측 비교');await dispose();await flush();assert.equal(requests.filter(request=>request.url.pathname.endsWith('/sessions')).length,1);assert.equal(requests.filter(request=>request.url.pathname.endsWith('/close')).length,1);
 }finally{if(root)await dispose();}
});
