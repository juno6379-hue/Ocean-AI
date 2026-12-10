// Isolated synthetic HTTP + real React DOM. No scores here are operating results.
import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {catalog,queue,queuePage,queueList,campaign,comparison,reliability,expansion,campaignId,deepId,session} from './fusion-expansion-fixtures.mjs';
const win=new Window({url:'http://localhost/forecasting?workspace=fusion-expansion'});
for(const key of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[key]=key==='window'?win:win[key];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client'),{MemoryRouter}=await import('react-router-dom');
const Page=(await import(compile(resolve(frontend,'components/FusionExpansionWorkspace.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
let root,container,requests,c,q,current,downloaded;
async function flush(){await act(async()=>new Promise(resolve=>setTimeout(resolve,12)));}
async function mount({kind='SCALAR',hook,hidden=false,withCampaign=false,withConfidence=false}={}){
 c=catalog();c.cases[0].target_type=kind;q=queue(c);current=campaign('CLASSICAL',kind);const confidenceValue=withConfidence?reliability(current):null;requests=[];downloaded=[];
 Object.defineProperty(document,'visibilityState',{value:hidden?'hidden':'visible',configurable:true});client.setOperatorToken('operator-private-must-not-leak');
 globalThis.URL.createObjectURL=blob=>{downloaded.push(blob);return 'blob:isolated-download';};globalThis.URL.revokeObjectURL=()=>{};win.HTMLAnchorElement.prototype.click=function(){};
 globalThis.fetch=async(input,init={})=>{const url=new URL(String(input),'http://localhost'),body=JSON.parse(init.body||'{}'),request={url,init,body};requests.push(request);assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.cache,'no-store');assert.equal(init.redirect,'error');if(url.search){assert.deepEqual([...url.searchParams.keys()],['case_ids']);assert.ok(url.searchParams.get('case_ids').split(',').length<=50);}
  const respond=()=>{if(url.pathname.endsWith('/context'))return json(c);if(url.pathname.endsWith('/expansions'))return json(queueList());if(url.pathname.endsWith('/expansions/'+expansion))return json(queuePage(q,url.searchParams.get('case_ids')?.split(',')));if(url.pathname.endsWith('/campaigns/'+campaignId))return json(current);if(url.pathname.endsWith('/campaigns/'+deepId)){current=campaign('DEEP',kind);return json(current);}if(url.pathname.endsWith('/reliability'))return confidenceValue?json(confidenceValue):json({detail:{code:'FUSION_RELIABILITY_NOT_READY'}},409);if(url.pathname.endsWith('/sessions')){assert.deepEqual(body,{});return json(session);}if(url.pathname.endsWith('/close')){assert.equal(init.keepalive,true);assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);assert.deepEqual(body,{expected_session_revision:1});return json({status:'CLOSED'});}if(url.pathname.endsWith('/compare')){assert.equal(body.stage,current.stage);assert.equal(body.expected_pair_population_sha256,current.pair_population_sha256_by_node[body.split][current.dataset.node_ids[body.node_index]]);assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);return json(comparison(current,body));}throw new Error('Unexpected isolated path '+url.pathname);};return hook?hook(request,respond):respond();};
 container=document.createElement('div');document.body.append(container);root=createRoot(container);await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:['/forecasting?workspace=fusion-expansion&expansion='+expansion+(withCampaign?'&campaign='+campaignId:'')]},React.createElement(Page))));await flush();await flush();
}
async function dispose(){await act(async()=>root?.unmount());root=null;container?.remove();client.clearOperatorToken();await win.happyDOM.cancelAsync();}
const labelled=label=>container.querySelector(`[aria-label="${label}"]`),button=text=>[...container.querySelectorAll('button')].find(b=>b.textContent.trim()===text);
async function click(node){assert.ok(node&&!node.disabled);await act(async()=>node.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();await flush();}
async function change(label,value){const e=labelled(label);assert.ok(e);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e),'value').set.call(e,value);e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('All 218 items and 325 legacy codes remain visible as separate denominators while each list renders at most fifty rows',async()=>{
 try{await mount();assert.equal(labelled('전체 확장 관측항목').options.length,219);assert.equal(container.querySelectorAll('.fex-channel-table tbody tr').length,50);assert.equal(container.querySelectorAll('.fex-cohort-panel tbody tr').length,50);assert.match(container.textContent,/등록·과거 코드 325개/);assert.match(container.textContent,/현재 원천 보유 코드 138개/);assert.ok(container.querySelectorAll('tr').length<160);assert.equal(requests.some(r=>r.init.method==='POST'),false);await click(labelled('다음 비교 cohort'));assert.equal(container.querySelectorAll('.fex-cohort-panel tbody tr').length,10);await change('전체 확장 관측항목','GNSS_X');assert.match(container.textContent,/GNSS_COORDINATE_PROTOCOL_REQUIRED/);assert.match(container.textContent,/준비된 비교 cohort가 없습니다/);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);
 }finally{await dispose();}
});

test('Selecting an actual case fetches only its detail and comparison uses the chosen node hash and fixed stage',async()=>{
 try{await mount();await change('전체 확장 관측항목','WATER_TEMP');await click(container.querySelector('.fex-cohort-panel tbody td button'));assert.equal(requests.filter(r=>r.url.pathname.endsWith('/campaigns/'+campaignId)).length,1);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);await click(button('선택 모델 실측 비교'));assert.equal(container.querySelectorAll('svg[role="img"]').length,2);const first=requests.findLast(r=>r.url.pathname.endsWith('/compare'));assert.equal(first.body.stage,'CLASSICAL');assert.equal(first.body.node_index,0);assert.match(container.textContent,/20\.125/);await change('확장 비교 관측소','1');assert.equal(container.querySelectorAll('svg[role="img"]').length,0);await click(button('선택 모델 실측 비교'));assert.equal(requests.findLast(r=>r.url.pathname.endsWith('/compare')).body.node_index,1);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/sessions')).length,1);assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);assert.equal(container.textContent.includes(session.lab_token),false);
 }finally{await dispose();}
});

test('Foreign stage, population and dataset responses cannot become graphs',async()=>{
 let failure='population';
 try{await mount({withCampaign:true,hook:(request,respond)=>{if(request.url.pathname.endsWith('/compare')){const p=comparison(current,request.body);if(failure==='population')p.pair_population_sha256=p.global_pair_population_sha256;else p.stage='DEEP';return json(p);}return respond();}});await click(button('선택 모델 실측 비교'));assert.equal(container.querySelectorAll('svg[role="img"]').length,0);assert.match(container.querySelector('[role="alert"]').textContent,/모집단/);failure='stage';await click(button('선택 모델 실측 비교'));assert.equal(container.querySelectorAll('svg[role="img"]').length,0);assert.match(container.querySelector('[role="alert"]').textContent,/학습 단계/);
 }finally{await dispose();}
});

test('CSV and JSON downloads retain exact native components, stage, population and source identities',async()=>{
 try{await mount({kind:'CIRCULAR',withCampaign:true});await click(button('선택 모델 실측 비교'));await click(button('CSV'));await click(button('JSON'));assert.equal(downloaded.length,2);const csv=await downloaded[0].text(),value=JSON.parse(await downloaded[1].text());assert.match(csv,/actual_sin/);assert.match(csv,/dataset_manifest_sha256/);assert.equal(value.stage,'CLASSICAL');assert.equal(value.case_id,c.cases[0].case_id);assert.equal(value.pair_population_sha256,current.pair_population_sha256_by_node.TEST[current.dataset.node_ids[0]]);assert.equal(value.rows[0].actual[0],Math.sin(359*Math.PI/180));
 }finally{await dispose();}
});

test('A late create after unmount is reclaimed, never followed by model inference',async()=>{
 let releaseCreate;
 try{await mount({withCampaign:true,hook:(request,respond)=>request.url.pathname.endsWith('/sessions')?new Promise(resolve=>{releaseCreate=()=>resolve(respond());}):respond()});await click(button('선택 모델 실측 비교'));assert.equal(requests.find(r=>r.url.pathname.endsWith('/sessions')).init.signal,undefined);await dispose();await act(async()=>releaseCreate());await flush();assert.equal(requests.filter(r=>r.url.pathname.endsWith('/compare')).length,0);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/close')).length,1);
 }finally{if(root)await dispose();}
});

test('Hidden tabs pause detail and queue polling; becoming visible fetches one selected context without duplicating inventory',async()=>{
 try{await mount({hidden:true,withCampaign:true});assert.equal(requests.filter(r=>r.url.pathname.endsWith('/expansions/'+expansion)).length,0);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/campaigns/'+campaignId)).length,0);Object.defineProperty(document,'visibilityState',{value:'visible',configurable:true});await act(async()=>document.dispatchEvent(new Event('visibilitychange')));await flush();await flush();assert.equal(requests.filter(r=>r.url.pathname.endsWith('/expansions/'+expansion)).length,1);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/campaigns/'+campaignId)).length,1);assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);assert.equal(container.querySelectorAll('svg[role="img"]').length,0);
 }finally{await dispose();}
});

test('Loading or failed catalog requests never display a false empty completed catalogue',async()=>{
 let unblock;
 try{await mount({hook:(request,respond)=>request.url.pathname.endsWith('/context')?new Promise(resolve=>{unblock=()=>resolve(json({detail:{code:'SOURCE_UNAVAILABLE'}},503));}):respond()});assert.match(container.textContent,/전체 항목·관측소·준비 근거를 조회/);assert.equal(labelled('전체 확장 관측항목'),null);await act(async()=>unblock());await flush();assert.match(container.textContent,/SOURCE_UNAVAILABLE/);assert.equal(labelled('전체 확장 관측항목'),null);
 }finally{await dispose();}
});

test('Scope and input filters remove old curves and never substitute an unavailable combination',async()=>{
 try{await mount({withCampaign:true});await click(button('선택 모델 실측 비교'));await change('확장 비교 학습 범위','POOLED');assert.equal(container.querySelectorAll('svg[role="img"]').length,0);await change('확장 비교 입력','MULTIVARIATE');await click(button('선택 모델 실측 비교'));assert.ok(requests.findLast(r=>r.url.pathname.endsWith('/compare')).body.model_ids.every(id=>id.startsWith('fg-ridge')));await change('확장 비교 입력','UNIVARIATE');assert.equal(container.querySelectorAll('svg[role="img"]').length,0);assert.equal(button('선택 모델 실측 비교').disabled,true);assert.match(container.textContent,/완료된 저장 모델이 없습니다/);
 }finally{await dispose();}
});

test('Classical and deep stages use different saved campaigns and display prior-stage TEST exposure without replacing the selector',async()=>{
 try{await mount({withCampaign:true});await click(button('선택 모델 실측 비교'));await change('전체 확장 실제 실행',deepId);assert.equal(container.querySelectorAll('svg[role="img"]').length,0);assert.match(container.textContent,/이전 TEST 노출 단계: CLASSICAL/);assert.match(container.textContent,/단계 DEEP/);await click(button('선택 모델 실측 비교'));const post=requests.findLast(r=>r.url.pathname.endsWith('/compare'));assert.equal(post.body.stage,'DEEP');assert.ok(post.url.pathname.includes(deepId));assert.equal(requests.filter(r=>r.url.pathname.endsWith('/context')).length,1);
 }finally{await dispose();}
});

test('A missing runner cannot hide the complete source catalogue or turn planned metadata into completed learning',async()=>{
 try{await mount({hook:(request,respond)=>request.url.pathname.endsWith('/expansions')?json({detail:{code:'FUSION_EXPANSION_IMPLEMENTATION_NOT_READY'}},503):respond()});assert.equal(labelled('전체 확장 관측항목').options.length,219);assert.equal(container.querySelectorAll('.fex-channel-table tbody tr').length,50);assert.match(container.textContent,/학습 실행 목록/);assert.match(container.textContent,/IMPLEMENTATION_NOT_READY/);assert.equal(requests.some(r=>r.init.method==='POST'),false);
 }finally{await dispose();}
});

test('Node and Macro uncertainty stay separate for ragged data and preserve frozen Validation badges',async()=>{
 try{await mount({withCampaign:true,withConfidence:true});assert.match(container.textContent,/현재 TEST에서 개선 근거/);await change('확장 신뢰도 집계','MACRO');assert.match(container.textContent,/포함 관측소 코드 동등 가중/);assert.match(container.textContent,/Validation 선정/);assert.match(container.textContent,/0\.2 ~ 1\.8/);assert.equal(container.querySelectorAll('svg[role="img"]').length,0,'Confidence metadata does not fabricate observation curves');
 }finally{await dispose();}
});
