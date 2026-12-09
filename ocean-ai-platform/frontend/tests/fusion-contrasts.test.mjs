// Synthetic contract/interaction fixtures. These numbers are not training scores.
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
const data=await import(compile(resolve(frontend,'data/fusionContrasts.ts'))),Panel=(await import(compile(resolve(frontend,'components/FusionContrastPanel.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
const hash='a'.repeat(64),id='fusion-'+'b'.repeat(24);
function fixtures(){
 const groups=[];
 const add=(family,scope,feature_set,alpha)=>groups.push({group_id:`fg-${groups.length}`,family,scope,feature_set,parameters:alpha===undefined?{}:{alpha}});
 for(const a of [.1,1,10])for(const scope of ['LOCAL','POOLED'])for(const f of ['UNIVARIATE','MULTIVARIATE'])add('Ridge',scope,f,a);
 for(const family of ['TemporalGNN','TemporalGRU','STGCN','TemporalCNN_NoGraph'])for(const f of ['UNIVARIATE','MULTIVARIATE'])add(family,'POOLED',f);
 const c={campaign_id:id,report_sha256:hash,test_evaluated:true,selection_frozen:true,groups,dataset:{dataset_id:id,manifest_sha256:hash,node_ids:['A','B','C'],horizons_minutes:[60,360,1440]}};
 const contrasts=data.expectedFusionContrasts(c).map((d,i)=>({...d,contrast_id:`contrast-${i}`}));
 const rows=contrasts.flatMap(d=>['ALL_NODES_MACRO','A','B','C'].flatMap(station=>[60,360,1440].flatMap(horizon_minutes=>[7,3,14].map(block_days=>({contrast_id:d.contrast_id,station,horizon_minutes,block_days,reference_rmse:2,candidate_rmse:1,rmse_improvement:1,skill_vs_reference:.5,improvement_interval:{low:.8,high:1.2,confidence_level:.95,finite_replicates:2000},skill_interval:{low:.4,high:.6,confidence_level:.95,finite_replicates:2000},interpretation:'SUPPORTED_IMPROVEMENT_WITHIN_FIXED_TEST'})))));
 return [c,{schema_version:'fusion-direct-contrasts-1',campaign_id:id,report_sha256:hash,dataset_id:id,dataset_manifest_sha256:hash,contrast_plan_sha256:hash,pretest_frozen:true,test_reselection:false,protocol:{bootstrap_replicates:2000,primary_block_days:7,confidence_level:.95,familywise_error_control_claimed:false},contrasts,rows,markers}];
}
test('Exactly sixteen planned input, pooling and graph pairs bind all station/horizon/block rows',()=>{
 const [c,v]=fixtures();assert.equal(data.readFusionContrasts(v,c).rows.length,576);
 assert.deepEqual(Object.fromEntries(['MULTIVARIATE_EFFECT','POOLING_EFFECT','GRAPH_EFFECT'].map(k=>[k,v.contrasts.filter(d=>d.category===k).length])),{MULTIVARIATE_EFFECT:6,POOLING_EFFECT:6,GRAPH_EFFECT:4});
 for(const mutate of [v=>v.dataset_id='fusion-'+'f'.repeat(24),v=>v.pretest_frozen=false,v=>v.test_reselection=true,v=>v.protocol.familywise_error_control_claimed=true,v=>v.contrasts[0].reference_group_id=v.contrasts[0].candidate_group_id,v=>v.rows.pop(),v=>v.rows[0].station='FOREIGN',v=>v.rows[0].horizon_minutes=999,v=>v.rows[0].improvement_interval.low=3,v=>v.rows[0].skill_vs_reference=.9,v=>v.rows[0].interpretation='SUPPORTED_WORSE_WITHIN_FIXED_TEST',v=>v.rows[1]={...v.rows[0]}]){
  const bad=structuredClone(v);mutate(bad);assert.throws(()=>data.readFusionContrasts(bad,c));
 }
});
test('Missing or ambiguous reference group cannot silently become a different contrast',()=>{
 const [c]=fixtures();c.groups.push({...c.groups[0]});assert.throws(()=>data.expectedFusionContrasts(c));
});
async function flush(){await act(async()=>new Promise(resolve=>setTimeout(resolve,10)));}
test('Actual UI contract switches graph/input contrast, horizon, block and node without operating identity',async()=>{
 const [c,v]=fixtures();let calls=0;const box=document.createElement('div');document.body.append(box);const root=createRoot(box);
 client.setOperatorToken('must-not-leak');
 globalThis.fetch=async(input,init)=>{calls++;assert.ok(String(input).endsWith(`/fusion/campaigns/${id}/contrasts`));assert.equal(init.credentials,'omit');assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(new Headers(init.headers).has('X-Prediction-Lab-Token'),false);return json(v);};
 try{
  await act(async()=>root.render(React.createElement(Panel,{campaign:c,node:0})));await flush();
  assert.equal(box.querySelectorAll('tbody tr').length,4);assert.match(box.textContent,/그래프 모델과 NoGraph 대조/);
  const change=async(label,value)=>{const s=box.querySelector(`[aria-label="${label}"]`);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(s),'value').set.call(s,value);s.dispatchEvent(new Event('change',{bubbles:true}));});await flush();};
  await change('직접 비교 목적','MULTIVARIATE_EFFECT');assert.equal(box.querySelectorAll('tbody tr').length,6);
  await change('직접 비교 예측시간','360');await change('직접 비교 시간 블록','14');
  await act(async()=>root.render(React.createElement(Panel,{campaign:c,node:1})));await flush();
  assert.match(box.textContent,/B · 같은 TEST/);assert.equal(box.querySelectorAll('tbody tr').length,6);assert.equal(calls,1);
  assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);
 }finally{await act(async()=>root.unmount());box.remove();client.clearOperatorToken();await win.happyDOM.cancelAsync();}
});
test('Unopened TEST never triggers a direct-contrast request',async()=>{
 const [c]=fixtures();c.test_evaluated=false;c.selection_frozen=false;let calls=0;globalThis.fetch=async()=>{calls++;throw new Error('unexpected TEST read');};
 const box=document.createElement('div');document.body.append(box);const root=createRoot(box);
 try{await act(async()=>root.render(React.createElement(Panel,{campaign:c,node:0})));await flush();assert.equal(calls,0);assert.equal(box.querySelectorAll('tbody tr').length,0);assert.match(box.textContent,/선정 동결 뒤 TEST 평가/);}
 finally{await act(async()=>root.unmount());box.remove();await win.happyDOM.cancelAsync();}
});
