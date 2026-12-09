// Isolated synthetic metrics exercise the publication gate; these are not model results.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {markers} from './prediction-lab-fixtures.mjs';
const win=new Window({url:'http://localhost/forecasting?workspace=long-term'});
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[key]=key==='window'?win:win[key];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const Page=(await import(compile(resolve(frontend,'components/LongTermForecastMetrics.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
const lab=await import(compile(resolve(frontend,'data/predictionLab.ts')));
const contract=await import(compile(resolve(frontend,'data/longTermForecast.ts')));
const id='long-study-0123456789abcdef0123',hash='a'.repeat(64),manifest='b'.repeat(64);
const study=()=>({study_id:id,test_evaluated:true,report_sha256:hash,metrics_manifest_sha256:manifest});
const context=()=>({station_code:'DT_0001',scope:'LOCAL',features:'UNIVARIATE',lookback_hours:6,target_mode:'DIRECT',horizon_days:7,split:'TEST',experiment_keys:['LOCAL:UNIVARIATE:L6:DIRECT:Ridge-a1']});
const query=()=>({...context(),aggregation:'STATION',period:null});
function rowContext(q,reference){return {...Object.fromEntries(['scope','features','lookback_hours','target_mode'].map(k=>[k,reference?{scope:'LOCAL',features:'UNIVARIATE',lookback_hours:6,target_mode:'DIRECT'}[k]:q[k]])),horizon_days:q.horizon_days,period:q.period??'ALL',level:q.period?'MONTH':q.aggregation==='STATION'?'STATION':'ALL',aggregation:q.aggregation,station_code:q.aggregation==='STATION'?q.station_code:null,validation_selected_configuration:q.aggregation==='STATION'?false:null,validation_selected_policy:q.aggregation==='STATION'?false:null,is_reference:reference,role:reference?'REFERENCE':'CANDIDATE'};}
function packet(q=query()){
 return {schema_version:'long-term-forecast-metrics-1',study_id:id,report_sha256:hash,manifest_sha256:manifest,markers,source:'ACTUAL',split:'TEST',weighting:'EQUAL_SOURCE_CODE_NOT_PHYSICAL_STATION_INDEPENDENCE',
 query:q,returned_rows:2,total_rows:2,available_months:['2017-01','2017-02'],rows:[
 {experiment_key:'LOCAL:UNIVARIATE:L6:DIRECT:Persistence',family:'Persistence',config_id:'Persistence',...rowContext(q,true),mae:12,rmse:15,bias:2,r2:.2,skill_vs_persistence:0,samples:48,station_count:1},
 {experiment_key:[q.scope,q.features,'L'+q.lookback_hours,q.target_mode,'Ridge-a1'].join(':'),family:'Ridge',config_id:'Ridge-a1',...rowContext(q,false),mae:6.125,rmse:8.25,bias:-.5,r2:.8,skill_vs_persistence:.45,samples:48,station_count:1}]};
}
let root,container,requests;
async function flush(){await act(async()=>{await new Promise(r=>setTimeout(r,10));});}
async function mount(s=study(),c=context(),respond){
 requests=[];client.setOperatorToken('must-not-leak');globalThis.fetch=async(input,init={})=>{
  const url=new URL(String(input),'http://localhost');requests.push({url,init});assert.equal(init.method,'GET');
  assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.cache,'no-store');
  const q=Object.fromEntries(url.searchParams);for(const k of ['lookback_hours','horizon_days'])q[k]=Number(q[k]);q.period=q.period??null;q.station_code=q.station_code??null;
  return json(respond?respond(q):packet(q));
 };
 container=document.createElement('div');document.body.append(container);root=createRoot(container);await act(async()=>root.render(React.createElement(Page,{study:s,context:c})));await flush();
}
async function dispose(){await act(async()=>root?.unmount());container?.remove();client.clearOperatorToken();await win.happyDOM.cancelAsync();}
async function change(label,value){const node=container.querySelector(`[aria-label="${label}"]`);assert.ok(node);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node),'value').set.call(node,value);node.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('Independent TEST metrics stay closed until evaluation publication and the graph selects TEST',async()=>{
 try{await mount({...study(),test_evaluated:false});assert.equal(requests.length,0);assert.equal(container.querySelector('table'),null);assert.match(container.textContent,/현재는 TEST 점수/);}finally{await dispose();}
 try{await mount(study(),{...context(),split:'VALIDATION'});assert.equal(requests.length,0);assert.match(container.textContent,/평가 구간을 TEST/);}finally{await dispose();}
});

test('Metrics inherit graph context, respect selected models and switch Macro/month without leaking identity',async()=>{
 try{await mount();const first=requests[0].url.searchParams;assert.equal(first.get('expected_report_sha256'),hash);assert.equal(first.get('station_code'),'DT_0001');assert.equal(first.get('horizon_days'),'7');assert.match(container.querySelector('tbody').textContent,/6\.125/);assert.doesNotMatch(container.querySelector('tbody').textContent,/Persistence/);
 await change('장기 TEST 집계','MACRO');assert.equal(requests.at(-1).url.searchParams.has('station_code'),false);assert.equal(requests.at(-1).url.searchParams.get('aggregation'),'MACRO');
 await change('장기 TEST 월','2017-02');assert.equal(requests.at(-1).url.searchParams.get('period'),'2017-02');assert.match(container.textContent,/목표시각 기준 월/);assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);
 }finally{await dispose();}
});

test('A foreign report cannot produce scores and an empty month remains unavailable',async()=>{
 try{await mount(study(),context(),q=>({...packet(q),report_sha256:'c'.repeat(64)}));assert.ok(container.querySelector('[role="alert"]'));assert.equal(container.querySelector('table'),null);}finally{await dispose();}
 try{await mount(study(),context(),q=>({...packet(q),rows:[],total_rows:0,returned_rows:0}));assert.equal(container.querySelector('table'),null);assert.match(container.textContent,/점수를 0으로 대체하지 않습니다/);}finally{await dispose();}
});

test('Metric contract rejects cross-context, duplicate, malformed and nonfinite rows while preserving export precision',()=>{
 const good=packet();assert.equal(contract.readLongTermMetrics(good,study(),query()),good);
 for(const mutate of [v=>v.query.scope='POOLED',v=>v.split='VALIDATION',v=>v.source='SAMPLE',v=>v.rows[1].station_code='FOREIGN',v=>v.rows[1].horizon_days=30,v=>v.rows[1].period='2018-05',v=>v.rows[1].scope='POOLED',v=>v.rows[1].aggregation='MICRO',v=>v.rows[1].is_reference=true,v=>v.rows[1].validation_selected_policy='false',v=>v.rows[1].experiment_key='FOREIGN:Ridge-a1',v=>v.manifest_sha256='c'.repeat(64),v=>v.rows[0].r2=Infinity,v=>v.rows[0].samples=0,v=>v.rows[0].rmse=-1,v=>{v.rows[1]={...v.rows[0]};}]){const wrong=structuredClone(good);mutate(wrong);assert.throws(()=>contract.readLongTermMetrics(wrong,study(),query()));}
 assert.match(contract.longTermMetricsCSV(good),/"6\.125"/);assert.match(contract.longTermMetricsCSV(good),/"-0\.5"/);const csv=contract.longTermMetricsCSV(good);for(const key of ['requested_aggregation','requested_scope','requested_features','requested_lookback_hours','requested_target_mode','report_sha256','manifest_sha256','experiment_key'])assert.ok(csv.includes('"'+key+'"'));assert.ok(csv.includes(hash));
});

test('Metrics GET accepts only bounded namespace query fields and rejects mutations, duplicate parameters or URL credentials',async()=>{
 const requests=[];globalThis.fetch=async(url,init)=>{requests.push({url,init});return json({ok:true});};
 const path='/long-term-studies/'+id+'/metrics?expected_report_sha256='+hash+'&scope=LOCAL';
 await lab.predictionLabRequest(path);assert.equal(requests.length,1);
 for(const invalid of [path+'&lab_token=secret',path+'&scope=POOLED',path+'#secret','https://example.com'+path])await assert.rejects(()=>lab.predictionLabRequest(invalid),/경로/);
 await assert.rejects(()=>lab.predictionLabRequest(path,{body:{mutate:true}}),/경로/);assert.equal(requests.length,1);
});
