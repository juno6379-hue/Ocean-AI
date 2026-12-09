// Isolated synthetic UI/contract cases; scores below are not actual results.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {markers} from './prediction-lab-fixtures.mjs';

const win=new Window({url:'http://localhost/forecasting?workspace=fusion'});
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[key]=key==='window'?win:win[key];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client');
const {MemoryRouter}=await import('react-router-dom');
const Page=(await import(compile(resolve(frontend,'components/FusionModelWorkspace.tsx')))).default;
const contract=await import(compile(resolve(frontend,'data/fusionModels.ts')));
const client=await import(compile(resolve(frontend,'api/client.ts'))),lab=await import(compile(resolve(frontend,'data/predictionLab.ts')));
const id='fusion-'+'a'.repeat(24),hash='b'.repeat(64),file='c'.repeat(64),pgroup='fg-baseline',rgroup='fg-ridge';
const session={lab_id:'plab-'+'d'.repeat(32),lab_token:'prediction-lab-fixture-private',session_revision:1,markers};
const seeds=[20261209,20261210,20261211];
function campaign(kind='SCALAR'){
 const groups=[{group_id:pgroup,family:'Persistence',scope:'LOCAL',feature_set:'UNIVARIATE',parameters:{}},{group_id:rgroup,family:'Ridge',scope:'POOLED',feature_set:'MULTIVARIATE',parameters:{alpha:1}}];
 return {schema_version:'fusion-benchmark-1',campaign_id:id,markers,plan_sha256:hash,status:'SUCCEEDED',phase:'COMPLETE',selection_frozen:true,test_evaluated:true,report_sha256:hash,validation_snapshot_sha256:hash,total_candidates:6,completed_candidates:6,failed_candidates:0,
  dataset:{dataset_id:id,manifest_sha256:hash,target_type:kind,node_ids:['EXACT_A','EXACT_B'],target_components:kind==='SCALAR'?['WATER_TEMP']:kind==='CIRCULAR'?['sin','cos']:['NUMERIC_X','NUMERIC_Y'],horizons_minutes:[60,360,1440],lookback_steps:24,features:[{key:'WATER_TEMP'},{key:'AIR_PRES'}],split_counts:{TRAIN:1200,VALIDATION:1300,TEST:2},window:{start:'2023-01-01 00:00:00',train_end:'2025-01-01 00:00:00',validation_end:'2026-01-01 00:00:00',end:'2026-07-01 00:00:00'}},
  protocol:{seeds},groups,models:groups.flatMap(g=>seeds.map(seed=>({...g,seed,model_id:g.group_id+'-'+seed,status:'SUCCEEDED',training_summary:{actual_epochs:30}}))),selected_by_node_horizon:{EXACT_A:{'60':rgroup,'360':rgroup,'1440':rgroup},EXACT_B:{'60':pgroup,'360':pgroup,'1440':pgroup}},selected_by_horizon:{'60':rgroup,'360':rgroup,'1440':rgroup}};
}
function comparison(c,body){
 const kind=c.dataset.target_type;
 return {schema_version:'fusion-comparison-1',campaign_id:id,dataset_id:id,dataset_manifest_sha256:hash,report_sha256:hash,comparison_sha256:file,split:body.split,node_index:body.node_index,node_id:c.dataset.node_ids[body.node_index],horizon_hours:body.horizon_hours,target_type:kind,target_components:c.dataset.target_components,selection_basis:'VALIDATION_ONLY',selected_group_id:c.selected_by_node_horizon[c.dataset.node_ids[body.node_index]][body.horizon_hours*60],markers,
  metrics_scope:'ENTIRE_FIXED_SPLIT_POPULATION_NOT_DISPLAY_PAGE',total_rows:2,returned_rows:2,offset:0,metrics:body.model_ids.map(model_id=>({model_id,samples:2,mae:1,rmse:1,bias:kind==='VECTOR'?null:0,component_bias:kind==='VECTOR'?[.1,-.1]:undefined,r2:kind==='SCALAR'?.8:null,skill_vs_persistence:.2})),
  rows:[0,1].map(i=>{const origin=`2026-02-01 ${i?'06':'00'}:00:00`,actual=kind==='SCALAR'?[20+i]:kind==='CIRCULAR'?circle(i?1:359):[3,4];return {pair_id:String(i+1).repeat(64),origin_time:origin,target_time:new Date(Date.parse(origin.replace(' ','T')+'Z')+body.horizon_hours*3600000).toISOString().slice(0,19).replace('T',' '),actual,predictions:Object.fromEntries(body.model_ids.map(k=>[k,kind==='SCALAR'?[actual[0]+1]:kind==='CIRCULAR'?circle(i?359:1):[4,3]]))};})};
}
function circle(d){const r=d*Math.PI/180;return [Math.sin(r),Math.cos(r)];}
let root,container,requests,c;
async function flush(){await act(async()=>new Promise(resolve=>setTimeout(resolve,10)));}
async function mount(kind='SCALAR',mutate){
 c=campaign(kind);requests=[];client.setOperatorToken('operator-must-not-leak');
 globalThis.fetch=async(input,init={})=>{const url=new URL(String(input),'http://localhost'),body=JSON.parse(init.body||'{}');requests.push({url,init,body});assert.equal(init.credentials,'omit');assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.cache,'no-store');
  if(url.pathname.endsWith('/fusion/context'))return json({schema_version:'fusion-workspace-context-1',datasets:[],blocked_preparations:[],methods:[],recovery:{},markers});
  if(url.pathname.endsWith('/contrasts'))return json({detail:{code:'FUSION_CONTRAST_NOT_READY'}},409);
  if(url.pathname.endsWith('/reliability'))return json({detail:{code:'FUSION_RELIABILITY_NOT_READY'}},409);
  if(url.pathname.endsWith('/fusion/campaigns'))return json({schema_version:'fusion-benchmark-1',campaigns:[c],markers});
  if(url.pathname.endsWith('/'+id))return json(c);
  if(url.pathname.endsWith('/sessions'))return json(session);
  if(url.pathname.endsWith('/close'))return json({status:'CLOSED'});
  if(url.pathname.endsWith('/compare')){const v=comparison(c,body);if(mutate)mutate(v);return json(v);}
  throw new Error('Unexpected isolated request '+url.pathname);
 };
 container=document.createElement('div');document.body.append(container);root=createRoot(container);
 await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:['/forecasting?workspace=fusion&campaign='+id]},React.createElement(Page))));await flush();await flush();
}
async function dispose(){await act(async()=>root?.unmount());container?.remove();client.clearOperatorToken();await win.happyDOM.cancelAsync();}
async function click(text){const b=[...container.querySelectorAll('button')].find(b=>b.textContent.trim()===text);assert.ok(b&&!b.disabled);await act(async()=>b.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();await flush();}
async function change(label,value){const e=container.querySelector(`[aria-label="${label}"]`);assert.ok(e);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),'value').set.call(e,value);e.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('Actual scalar scope is matched; changing station clears old graphs and keeps operator identity out',async()=>{
 try{await mount();await click('선택 모델 실측 비교');assert.equal(container.querySelectorAll('svg[role="img"]').length,2);assert.equal(requests.at(-1).body.node_index,0);assert.equal(new Headers(requests.at(-1).init.headers).get('X-Prediction-Lab-Token'),session.lab_token);await change('융합 비교 관측소','1');assert.equal(container.querySelectorAll('svg[role="img"]').length,0);await click('선택 모델 실측 비교');assert.equal(requests.at(-1).body.node_index,1);assert.ok(!container.textContent.includes(session.lab_token));assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);}finally{await dispose();}
});

test('Circular values use wrapped errors across 359 and 1 degrees and preserve raw component export',async()=>{
 try{await mount('CIRCULAR');await click('선택 모델 실측 비교');assert.equal(container.querySelectorAll('svg[role="img"]').length,2);const body=requests.findLast(r=>r.url.pathname.endsWith('/compare')).body,v=comparison(c,body),rows=contract.plotRows(v,'FIRST'),key=body.model_ids[0];assert.ok(Math.abs(rows[0].display_errors[key]-2)<1e-10);assert.ok(Math.abs(rows[1].display_errors[key]+2)<1e-10);assert.ok(Math.abs(rows[1].display_actual-361)<1e-10);const csv=contract.fusionCSV(v);assert.match(csv,/actual_sin/);assert.match(csv,/dataset_manifest_sha256/);}finally{await dispose();}
});

test('Vector projections distinguish components, magnitude and undefined zero-vector direction',async()=>{
 try{await mount('VECTOR');await click('선택 모델 실측 비교');assert.equal(container.querySelectorAll('svg[role="img"]').length,2);await change('벡터 표시 성분','MAGNITUDE');assert.equal(container.querySelectorAll('svg[role="img"]').length,2);assert.equal(contract.projection([3,4],'VECTOR','MAGNITUDE'),5);assert.equal(contract.projection([0,0],'VECTOR','ANGLE'),null);assert.match(container.textContent,/승인된 동\/북 방향/);}finally{await dispose();}
});

test('Foreign node response cannot draw a graph',async()=>{
 try{await mount('SCALAR',v=>v.node_id='FOREIGN');await click('선택 모델 실측 비교');assert.equal(container.querySelectorAll('svg[role="img"]').length,0);assert.match(container.querySelector('[role="alert"]').textContent,/관측소/);}finally{await dispose();}
});

test('Cross-type, wrong horizon, foreign dataset and full-metric population tampering are rejected',()=>{
 const s=campaign(),b={split:'TEST',node_index:0,horizon_hours:1,model_ids:s.models.slice(0,1).map(m=>m.model_id)};
 for(const mutate of [v=>v.target_type='VECTOR',v=>v.horizon_hours=6,v=>v.dataset_manifest_sha256='f'.repeat(64),v=>v.rows[0].target_time='2026-02-01 02:00:00',v=>v.metrics[0].samples=900]){
  const v=comparison(s,b);mutate(v);assert.throws(()=>contract.readFusionComparison(v,s,'TEST',0,1,b.model_ids));
 }
});

test('Fusion request allowlist is isolated and rejects read/write confusion, tokens and traversal',async()=>{
 const old=globalThis.fetch;const calls=[];globalThis.fetch=async(input,init)=>{calls.push({input,init});return json({ok:true});};
 try{await lab.predictionLabRequest('/fusion/context',{});assert.equal(calls.length,1);
  for(const path of ['/fusion/context?token=x','/fusion/campaigns/'+id+'/../context','/fusion/context#x'])await assert.rejects(()=>lab.predictionLabRequest(path,{}));
  await assert.rejects(()=>lab.predictionLabRequest('/fusion/context',{body:{}}));
  assert.equal(calls.length,1);
 }finally{globalThis.fetch=old;}
});

function confidenceFixture(){
 const c=campaign();c.groups.forEach(g=>g.status='SUCCEEDED');
 const intervals=()=>[7,3,14].map(block_days=>({block_days,resamples:2000,all_nodes_and_fixed_seeds_resampled_together:true,horizons:[0,1,2].map(index=>({index,rmse:1,baseline_rmse:2,rmse_improvement:1,skill_vs_persistence:.5,improvement_interval:{low:.2,high:1.5,confidence_level:.95,finite_replicates:2000},skill_interval:{low:.1,high:.75,confidence_level:.95,finite_replicates:2000},interpretation:'SUPPORTED_IMPROVEMENT_WITHIN_FIXED_TEST'}))}));
 const map=()=>Object.fromEntries(c.groups.map(g=>[g.group_id,intervals()]));
 const v={schema_version:'fusion-reliability-view-1',campaign_id:id,dataset_id:id,dataset_manifest_sha256:hash,report_sha256:hash,reliability_sha256:file,markers,analysis:{test_reselection:false,selection_performed:false,target_kind:'SCALAR',station_ids:c.dataset.node_ids,horizons_minutes:c.dataset.horizons_minutes,pair_population_sha256:hash,protocol_sha256:hash,protocol:{bootstrap_replicates:2000,confidence_level:.95,primary_block_days:7,familywise_error_control_claimed:false},confidence:map(),confidence_by_station:Object.fromEntries(c.dataset.node_ids.map(s=>[s,map()])),rows:[{model_key:rgroup,station:'EXACT_A',period:'ALL',horizon_minutes:60,samples:2,mae:1,rmse:1,skill_vs_persistence:.5,calendar_basis:'TARGET_NATIVE_VALID_TIME',validation_selected:true}]}};
 return [c,v];
}

test('Confidence must bind exact dataset, node, horizon, trained group and finite ordered intervals',()=>{
 const [c,v]=confidenceFixture();assert.equal(contract.readFusionReliability(v,c),v);
 for(const mutate of [
  x=>x.analysis.station_ids=[...x.analysis.station_ids].reverse(),
  x=>x.analysis.horizons_minutes=[60,360,999],
  x=>x.dataset_manifest_sha256='f'.repeat(64),
  x=>x.analysis.confidence['foreign']=x.analysis.confidence[rgroup],
  x=>x.analysis.confidence[rgroup][0].horizons[0].improvement_interval.low=2,
  x=>x.analysis.confidence[rgroup][0].horizons[0].rmse_improvement=10,
  x=>x.analysis.confidence[rgroup][0].horizons[0].interpretation='NO_CLEAR_DIFFERENCE_WITHIN_FIXED_TEST',
  x=>x.analysis.confidence[rgroup][0].horizons[0].skill_interval.confidence_level=.9,
  x=>x.analysis.rows[0].samples=-1,
  x=>x.analysis.rows[0].validation_selected=false,
 ]){const broken=structuredClone(v);mutate(broken);assert.throws(()=>contract.readFusionReliability(broken,c));}
});

test('Circular plot starts a new phase after a real observation gap',()=>{
 const c=campaign('CIRCULAR'),body={split:'TEST',node_index:0,horizon_hours:1,model_ids:[c.models[0].model_id]},p=comparison(c,body);
 p.rows[1].origin_time='2026-02-03 00:00:00';p.rows[1].target_time='2026-02-03 01:00:00';
 const rows=contract.plotRows(p,'FIRST');assert.ok(Math.abs(rows[1].display_actual-1)<1e-10);
});

test('Validation-selected late STGCN remains in the default ten groups and thirty-seed limit',()=>{
 const groups=[{group_id:'p',family:'Persistence',scope:'LOCAL',feature_set:'UNIVARIATE'}];
 for(const scope of ['LOCAL','POOLED'])for(const feature_set of ['UNIVARIATE','MULTIVARIATE'])groups.push({group_id:`ridge-${scope}-${feature_set}`,family:'Ridge',scope,feature_set,parameters:{alpha:1}});
 for(const family of ['TemporalGRU','TemporalCNN_NoGraph'])for(const scope of ['LOCAL','POOLED'])groups.push({group_id:`${family}-${scope}`,family,scope,feature_set:'MULTIVARIATE'});
 groups.push({group_id:'gnn',family:'TemporalGNN',scope:'POOLED',feature_set:'MULTIVARIATE'},{group_id:'chosen-stgcn',family:'STGCN',scope:'POOLED',feature_set:'MULTIVARIATE'});
 assert.equal(groups.length,11);
 const selected=contract.defaultFusionGroups(groups,'chosen-stgcn');
 assert.equal(selected[0],'chosen-stgcn');assert.ok(selected.includes('p'));assert.equal(selected.length,10);assert.ok(selected.length*3<=30);
 assert.equal(new Set(selected).size,selected.length);
});
