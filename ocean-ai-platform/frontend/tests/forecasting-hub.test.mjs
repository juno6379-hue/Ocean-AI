// Synthetic fixtures exercise actual shared hook and React DOM; these are not fitted results.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {catalog,queue,queuePage,queueList,campaign,comparison,expansion,campaignId,caseId,session,fileHash} from './fusion-expansion-fixtures.mjs';
import {markers} from './prediction-lab-fixtures.mjs';
const win=new Window({url:'http://localhost/forecasting?view=overview'});
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[key]=key==='window'?win:win[key];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client'),{MemoryRouter,useSearchParams}=await import('react-router-dom');
const useHub=(await import(compile(resolve(frontend,'data/useForecastingHub.ts')))).default;
const h=await import(compile(resolve(frontend,'data/forecastingHub.ts')));
const Explorer=(await import(compile(resolve(frontend,'components/forecasting/SourceExplorerView.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
let root,container,hub,requests,current,c,refs,downloads,navigateView;
const referenceId='fusion-'+'a'.repeat(24);
function reference(){const r=campaign();r.campaign_id=referenceId;r.dataset.dataset_id=referenceId;r.dataset.layout='SYNCHRONOUS_NODE_CUBE';r.comparison_sha256=fileHash;delete r.scope_version;delete r.expansion_id;delete r.case_id;delete r.stage;return r;}
function packet(r,b){const p=comparison(r,b);if(b.split==='VALIDATION')p.rows.forEach(row=>{row.origin_time=row.origin_time.replace('2026','2025');row.target_time=row.target_time.replace('2026','2025');});return p;}
function Harness(){hub=useHub();const [,setSearch]=useSearchParams();navigateView=view=>setSearch(old=>{const p=new URLSearchParams(old);p.set('view',view);return p;});return React.createElement('output',null,JSON.stringify({selection:hub.selection,error:hub.error,detailLoading:hub.detailLoading,campaign:hub.campaign?.campaign_id,rows:hub.rows.length,compareError:hub.comparison.error}));}
async function flush(){await act(async()=>new Promise(resolve=>setTimeout(resolve,15)));}
async function mount({path='/forecasting?view=overview&origin_mode=EXPANSION&expansion='+expansion+'&case='+caseId,hidden=false,source=false,hook,mutate}={}){
 c=catalog();current=campaign();refs=[reference()];if(mutate)mutate();requests=[];downloads=[];
 Object.defineProperty(document,'visibilityState',{value:hidden?'hidden':'visible',configurable:true});client.setOperatorToken('private-operator-identity');
 client.apiClient.defaults.adapter=async config=>({data:[{station_id:c.channels[0].station,name:'합성 관측소'}],status:200,statusText:'OK',headers:{},config});
 globalThis.URL.createObjectURL=blob=>{downloads.push(blob);return 'blob:isolated';};globalThis.URL.revokeObjectURL=()=>{};win.HTMLAnchorElement.prototype.click=function(){};
 globalThis.fetch=async(input,init={})=>{const url=new URL(String(input),'http://localhost'),body=JSON.parse(init.body||'{}'),r={url,init,body};requests.push(r);assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.cache,'no-store');assert.equal(init.redirect,'error');
  const respond=()=>{
   if(url.pathname.endsWith('/fusion-expansion/context'))return json(c);
   if(url.pathname.endsWith('/expansions'))return json(queueList());
   if(url.pathname.endsWith('/expansions/'+expansion)){const ids=url.searchParams.get('case_ids').split(',');assert.ok(ids.length<=50);return json(queuePage(queue(c),ids));}
   if(url.pathname.endsWith('/fusion/campaigns'))return json({schema_version:'fusion-benchmark-1',campaigns:refs,markers});
   if(url.pathname.endsWith('/fusion/campaigns/'+referenceId))return json(refs[0]);
   if(url.pathname.endsWith('/fusion-expansion/campaigns/'+campaignId))return json(current);
   if(url.pathname.endsWith('/reliability'))return json({detail:{code:'FUSION_RELIABILITY_NOT_READY'}},409);
   if(url.pathname.endsWith('/long-term-studies'))return json({schema_version:'long-term-forecast-campaign-1',studies:[{study_id:'long-study-'+'a'.repeat(20),status:'RUNNING',phase:'TRAIN_VALIDATION',completed_jobs:7,total_jobs:20}],markers});
   if(url.pathname.endsWith('/all-observations/campaigns'))return json({schema_version:'all-observation-benchmark-1',campaigns:[],markers});
   if(url.pathname.endsWith('/studies'))return json({schema_version:'seasonal-forecast-study-1',studies:[],markers});
   if(url.pathname.endsWith('/sessions'))return json(session);
   if(url.pathname.endsWith('/close')){assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);assert.deepEqual(body,{expected_session_revision:1});return json({status:'CLOSED'});}
   if(url.pathname.endsWith('/compare')){assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);const isRef=url.pathname.includes('/fusion/');if(isRef){assert.equal(body.stage,undefined);assert.equal(body.expected_pair_population_sha256,undefined);}else{assert.equal(body.stage,'CLASSICAL');assert.equal(body.expected_pair_population_sha256,current.pair_population_sha256_by_node[body.split][current.dataset.node_ids[body.node_index]]);}return json(packet(isRef?refs[0]:current,body));}
   throw new Error('Unexpected isolated path '+url.pathname);
  };return hook?hook(r,respond):respond();
 };
 container=document.createElement('div');document.body.append(container);root=createRoot(container);await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:[path]},React.createElement(source?Explorer:Harness))));await flush();await flush();await flush();
}
async function dispose(){await act(async()=>root?.unmount());root=null;container?.remove();client.clearOperatorToken();await flush();await win.happyDOM.cancelAsync();}
async function select(p){await act(async()=>hub.actions.select(p));await flush();await flush();}
async function compare(){await act(async()=>hub.actions.compare());await flush();}

test('Complete inventory retains all types and exact reported grain; supported metadata is never actual preparation',()=>{
 const raw=catalog(),ctx=h.hubContext(raw);assert.equal(ctx.items.length,218);assert.equal(ctx.channels.length,2127);assert.equal(ctx.items.at(-1).item_code,'GNSS_X');assert.equal(h.sourceReadiness(ctx.channels[0],ctx).state,'WAITING','a global ready cube cannot approve an arbitrary node channel');
 const ch=ctx.channels[0];ctx.cases=[{...ctx.cases[0],derived_target:false,target_item:ch.item,nodes:[{source:ch.source,station:ch.station,grain:ch.grain}],node_ids:[ch.station]}];assert.equal(h.sourceReadiness(ch,ctx).state,'READY');ctx.cases[0].nodes[0].grain={depth_step:'0',depth_from:'0',depth_to:'0'};assert.notEqual(h.sourceReadiness(ch,ctx).state,'READY');assert.match(h.grainLabel({depth_step:'0'}),/0/);
});
test('Observation span is explicitly discontinuous metadata and missing metrics stay null',()=>{
 const cov=h.observationCoverage([{first:'2024-01-01 00:00:00',last:'2026-01-01 00:00:00'}]);assert.ok(cov.spanYears>1.99&&cov.spanYears<2.01);assert.equal(cov.continuityVerified,false);const rows=h.metricRows(campaign(),h.readHubSelection(new URLSearchParams()));assert.equal(rows[0].rmse,null);assert.equal(rows[0].samples,null);
});
test('Selected source coverage excludes unrelated items, stations, source and depth and never substitutes requested window',()=>{
 const d=h.referenceDataset(reference()),n=d.nodes[0],base={item:'WATER_TEMP',source:n.source,station:n.station,grain:n.grain,first:'2024-01-01 00:00:00',last:'2026-06-30 23:00:00'};
 const rows=d.nodes.map(node=>({...base,source:node.source,station:node.station,grain:node.grain}));rows.push({...base,item:'GNSS_X',first:'2001-01-01 00:00:00'},{...base,grain:{depth_step:'0'},first:'2000-01-01 00:00:00'});
 const cov=h.datasetCoverage(d,rows);assert.equal(cov.start,'2024-01-01 00:00:00');assert.equal(cov.matchedChannels,d.nodes.length);assert.equal(h.datasetCoverage(d,[]).start,null);assert.equal(h.datasetCoverage(d,rows.slice(1)).start,null,'partial node coverage cannot stand in for the selected whole dataset');
});
test('User query keeps current view/source identities and model family rejects target types without limiting new models',()=>{
 const query=h.writeHubSelection(new URLSearchParams('view=simulation'),{originMode:'COMPLETED_FUSION',station:'EXACT',grainKey:'{"depth_step":"0"}',horizonHours:6});assert.equal(query.get('view'),'simulation');assert.equal(h.readHubSelection(query).originMode,'COMPLETED_FUSION');for(const family of ['SCALAR','CIRCULAR','VECTOR','VECTOR_UV']){const r=campaign();r.groups[0].family=family;assert.throws(()=>h.guardHubModelFamilies(r));}const r=campaign();r.models[0].family='NewScientificModel';assert.equal(h.guardHubModelFamilies(r),r);
});
test('Missing and None labels retain exact native codes without inventing meanings',()=>{
 for(const label of [null,'None',' none ','null','NULL','undefined','','   '])assert.equal(h.itemLabel('UNCONFIRMED_NATIVE_ITEM',label),'UNCONFIRMED_NATIVE_ITEM');
 const c=catalog();c.items[2].label='None';assert.equal(h.hubContext(c).items[2].label,c.items[2].item_code);assert.equal(h.itemLabel('WATER_TEMP','None'),'수온');
});
const csvObjects=value=>{const rows=value.split(/\r?\n/).map(line=>Array.from(line.matchAll(/"((?:[^"]|"")*)"(?:,|$)/g),m=>m[1].replaceAll('""','"')));return rows.slice(1).map(values=>Object.fromEntries(rows[0].map((k,i)=>[k,values[i]])));};
test('Expansion CSV preserves stage, exact node/global population hashes and signed component residuals for all target types',()=>{
 for(const kind of ['SCALAR','CIRCULAR','VECTOR']){
  const c=campaign('CLASSICAL',kind),key=c.models[0].model_id,b={split:'TEST',node_index:1,horizon_hours:6,model_ids:[key]},p=packet(c,b),rows=csvObjects(h.hubComparisonCSV(p,c,'EXPANSION'));
  assert.equal(rows[0].stage,'CLASSICAL');assert.equal(rows[0].node_index,'1');assert.equal(rows[0].node_id,c.dataset.node_ids[1]);assert.equal(rows[0].pair_population_sha256,p.pair_population_sha256);assert.equal(rows[0].global_pair_population_sha256,p.global_pair_population_sha256);assert.equal(rows[0].selected_group_id,p.selected_group_id);assert.equal(rows[0].pair_population_binding,'EXACT_NODE_AND_GLOBAL_POPULATION_SHA');
  for(let i=0;i<p.rows.length;i++)for(let d=0;d<p.target_components.length;d++){const component=p.target_components[d];assert.equal(Number(rows[i]['actual_'+component]),p.rows[i].actual[d]);assert.equal(Number(rows[i][key+'_prediction_'+component]),p.rows[i].predictions[key][d]);assert.equal(Number(rows[i][key+'_error_'+component]),p.rows[i].predictions[key][d]-p.rows[i].actual[d]);}
  if(kind==='CIRCULAR'){assert.equal(rows[0].component_error_units,'DIMENSIONLESS_SIN_COS');assert.ok(Math.abs(Number(rows[0][key+'_wrapped_error_degrees'])-2)<1e-10);assert.ok(Math.abs(Number(rows[1][key+'_wrapped_error_degrees'])+2)<1e-10);}
 }
});
test('Completed-reference CSV leaves unavailable population hashes empty, explains the binding and names source/node/scope in exports',()=>{
 const c=reference(),key=c.models[0].model_id,p=packet(c,{split:'TEST',node_index:0,horizon_hours:24,model_ids:[key]});delete p.pair_population_sha256;delete p.global_pair_population_sha256;
 const row=csvObjects(h.hubComparisonCSV(p,c,'COMPLETED_FUSION'))[0];assert.equal(row.pair_population_sha256,'');assert.equal(row.global_pair_population_sha256,'');assert.equal(row.stage,'');assert.equal(row.pair_population_binding,'PAIR_ID_REPORT_AND_COMPARISON_SHA_ONLY_NO_POPULATION_HASH');assert.equal(row.report_sha256,p.report_sha256);assert.equal(row.pair_id,p.rows[0].pair_id);
 const filename=h.comparisonFilename(p,c);assert.match(filename,/수온/);assert.ok(filename.includes(c.dataset.nodes[0].source));assert.ok(filename.includes(c.dataset.node_ids[0]));assert.match(filename,/24h-TEST/);assert.ok(!filename.includes(c.campaign_id));const other={...p,node_index:1};assert.notEqual(h.comparisonFilename(other,c),filename);
});
test('Reference dataset source, native target components and period must bind to exact campaign detail',()=>{
 const r=reference(),d=h.referenceDataset(r);assert.equal(d.caseId,'reference:'+referenceId);assert.equal(h.readHubReferenceCampaign(r,referenceId,d),r);for(const mutate of [r=>r.dataset.manifest_sha256='f'.repeat(64),r=>r.dataset.nodes[0].source='FOREIGN',r=>r.dataset.window.start='2011-01-01 00:00:00',r=>r.dataset.target_components=['SALINITY'],r=>r.dataset.features.reverse(),r=>r.dataset.horizons_minutes=[60,360,2880]]){const copy=structuredClone(r);mutate(copy);assert.throws(()=>h.readHubReferenceCampaign(copy,referenceId,d));}const v=reference();v.dataset.target_type='VECTOR';v.dataset.target_components=['GNSS_X','GNSS_Y'];assert.throws(()=>h.referenceDataset(v));
});
test('Shared hook requests one inventory, bounded fifty-case page, uses exact comparison and reclaims only its memory capability',async()=>{
 try{await mount();assert.equal(hub.campaign.campaign_id,campaignId);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);assert.equal(requests.some(r=>r.init.method==='POST'),false);assert.equal(hub.researchRuns.find(r=>r.kind==='long-term').total,20);await compare();assert.equal(hub.rows.length,2);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/sessions')).length,1);assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);await select({nodeIndex:1});assert.equal(hub.rows.length,0);await compare();assert.equal(requests.findLast(r=>r.url.pathname.endsWith('/compare')).body.node_index,1);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/sessions')).length,1);await dispose();assert.equal(requests.filter(r=>r.url.pathname.endsWith('/close')).length,1);
 }finally{if(root)await dispose();}
});
test('Changing an explicit node clears the pinned station without changing case or campaign',async()=>{
 try{await mount({path:'/forecasting?origin_mode=EXPANSION&expansion='+expansion+'&case='+caseId+'&station=CODE_0000'});await select({nodeIndex:1});assert.equal(hub.selection.station,'');assert.equal(hub.selection.caseId,caseId);assert.equal(hub.campaign.campaign_id,campaignId);assert.equal(hub.selection.nodeIndex,1);}finally{await dispose();}
});
test('Unavailable TEST is gated in URL and action without any compare POST',async()=>{
 try{await mount({path:'/forecasting?origin_mode=EXPANSION&expansion='+expansion+'&case='+caseId+'&split=TEST',mutate(){current.test_evaluated=false;current.selection_frozen=false;}});assert.equal(hub.selection.split,'VALIDATION');await select({split:'TEST'});assert.equal(hub.selection.split,'VALIDATION');assert.match(hub.comparison.error,/평가/);assert.equal(requests.some(r=>r.init.method==='POST'),false);}finally{await dispose();}
});
test('Hidden view pauses queue/detail then resumes without refetching full catalogue',async()=>{
 try{await mount({hidden:true});assert.equal(requests.some(r=>r.url.pathname.endsWith('/expansions/'+expansion)),false);Object.defineProperty(document,'visibilityState',{value:'visible',configurable:true});await act(async()=>document.dispatchEvent(new Event('visibilitychange')));await flush();await flush();assert.ok(hub.campaign);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);}finally{await dispose();}
});
test('Completed reference experiment is the real default and stays in its original API namespace',async()=>{
 try{await mount({path:'/forecasting?view=overview'});assert.equal(hub.selection.originMode,'COMPLETED_FUSION');assert.equal(hub.selection.expansionId,expansion);assert.equal(hub.queue.stage_counts.CLASSICAL.total,60);assert.equal(hub.campaign.campaign_id,referenceId);await compare();assert.equal(hub.rows.length,2);assert.ok(requests.findLast(r=>r.url.pathname.endsWith('/compare')).url.pathname.includes('/fusion/'));const csv=h.hubComparisonCSV(hub.packet,hub.campaign,hub.selection.originMode);assert.match(csv,/source/);assert.match(csv,/grain_json/);assert.match(csv,/UNAPPROVED/);assert.ok(!csv.includes(session.lab_token));await select({originMode:'EXPANSION'});assert.equal(hub.rows.length,0);assert.notEqual(hub.campaign?.campaign_id,referenceId);}finally{await dispose();}
});
test('Six-view navigation retains reference scope and global progress with one inventory request',async()=>{
 try{await mount({path:'/forecasting?view=overview'});for(const view of h.HUB_VIEWS){await act(async()=>navigateView(view));await flush();assert.equal(hub.selection.expansionId,expansion);assert.equal(hub.campaign.campaign_id,referenceId);assert.equal(hub.queue.stage_counts.CLASSICAL.total,60);}assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);}finally{await dispose();}
});
test('An item with no runnable case still exposes global stage counts without substituting a foreign model case',async()=>{
 try{await mount({path:'/forecasting?origin_mode=EXPANSION&item=GNSS_X'});assert.equal(hub.datasets.length,0);assert.equal(hub.campaign,null);assert.equal(hub.selection.caseId,'');assert.equal(hub.queue.stage_counts.CLASSICAL.total,60);assert.ok(requests.find(r=>r.url.pathname.endsWith('/expansions/'+expansion)));}finally{await dispose();}
});
test('Late capability creation after unmount closes itself and never runs comparison',async()=>{
 let resolveCreate;try{await mount({hook:(r,next)=>r.url.pathname.endsWith('/sessions')?new Promise(resolve=>{resolveCreate=()=>resolve(next());}):next()});let work;await act(async()=>{work=hub.actions.compare();});await flush();await dispose();await act(async()=>{resolveCreate();await work;});assert.equal(requests.filter(r=>r.url.pathname.endsWith('/compare')).length,0);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/close')).length,1);}finally{if(root)await dispose();}
});
test('A stale scope response cannot restore curves or foreign population; exact population guards remain active',async()=>{
 let release;try{await mount({hook:(r,next)=>r.url.pathname.endsWith('/compare')?new Promise(resolve=>{release=()=>resolve(next());}):next()});let work;await act(async()=>{work=hub.actions.compare();});await flush();await select({horizonHours:6});await act(async()=>{release();await work;});assert.equal(hub.rows.length,0);}finally{await dispose();}
});
test('Raw explorer paginates all channel types, has no learning/capability requests and preserves separate source purpose',async()=>{
 try{await mount({source:true,path:'/data-lake?view=source-explorer'});assert.equal(container.querySelector('[aria-label="원천탐색 관측항목"]').options.length,219);assert.equal(container.querySelectorAll('tbody tr').length,25);assert.equal(requests.some(r=>r.init.method==='POST'||r.url.pathname.includes('/campaigns')||r.url.pathname.includes('/expansions')),false);const next=container.querySelector('[aria-label="원천탐색 다음 페이지"]');await act(async()=>next.dispatchEvent(new MouseEvent('click',{bubbles:true})));assert.equal(container.querySelectorAll('tbody tr').length,25);assert.match(container.textContent,/218/);assert.match(container.textContent,/2,127/);}finally{await dispose();}
});
