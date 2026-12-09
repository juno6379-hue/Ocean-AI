import test from 'node:test';
import assert from 'node:assert/strict';
import {resolve} from 'node:path';
import {Window} from 'happy-dom';
import {compile,frontend,json} from './qc-sample-workspace-runtime.mjs';
import {fixture,listing,comparison,id,hash} from './forecast-study-fixtures.mjs';
import {session as baseSession} from './prediction-lab-fixtures.mjs';
const session={...baseSession,lab_id:'plab-'+'e'.repeat(32)};

const win=new Window({url:'http://localhost/forecasting?workspace=seasonal'});
for(const name of ['window','document','HTMLElement','SVGElement','Element','Node','MouseEvent','Event','MutationObserver','FormData'])globalThis[name]=name==='window'?win:win[name];
Object.defineProperty(globalThis,'navigator',{value:win.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('react'),{act}=React,{createRoot}=await import('react-dom/client'),{MemoryRouter}=await import('react-router-dom');
const Page=(await import(compile(resolve(frontend,'components/ForecastStudyWorkspace.tsx')))).default;
const client=await import(compile(resolve(frontend,'api/client.ts')));
let root,container,requests,study;
async function flush(){await act(async()=>{await new Promise(resolve=>setTimeout(resolve,12));});}
async function mount(status='SUCCEEDED',hook){study=fixture(status);requests=[];client.setOperatorToken('operator-secret-must-not-leak');globalThis.fetch=async(input,init={})=>{const url=new URL(String(input),'http://localhost'),body=init.body?JSON.parse(init.body):undefined,request={url,init,body};requests.push(request);assert.ok(url.pathname.startsWith('/api/prediction-lab/'));assert.equal(new Headers(init.headers).has('Authorization'),false);assert.equal(init.credentials,'omit');assert.equal(init.cache,'no-store');assert.equal(init.redirect,'error');
  const respond=()=>{if(url.pathname.endsWith('/studies'))return json(listing(status));if(url.pathname.endsWith('/studies/'+id))return json(study);if(url.pathname.endsWith('/sessions')){assert.equal(init.method,'POST');assert.deepEqual(body,{});return json(session);}if(url.pathname.endsWith('/close')){assert.equal(init.method,'POST');assert.equal(init.keepalive,true);assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);assert.deepEqual(body,{expected_session_revision:session.session_revision});return json({status:'CLOSED'});}if(url.pathname.endsWith('/compare')){assert.equal(init.method,'POST');assert.equal(new Headers(init.headers).get('X-Prediction-Lab-Token'),session.lab_token);assert.equal(body.expected_report_sha256,study.report_sha256,'Use the whole artifact hash, not its internal self hash');return json(comparison(study,body.cohort_id,body.horizon_minutes));}throw new Error('Unexpected isolated request '+url.pathname);};return hook?hook(request,respond):respond();};
 container=document.createElement('div');document.body.append(container);root=createRoot(container);await act(async()=>root.render(React.createElement(MemoryRouter,{initialEntries:['/forecasting?workspace=seasonal']},React.createElement(Page))));await flush();await flush();}
async function dispose(){await act(async()=>root?.unmount());container?.remove();root=null;client.clearOperatorToken();await win.happyDOM.cancelAsync();}
const labelled=label=>container.querySelector(`[aria-label="${label}"]`),button=text=>[...container.querySelectorAll('button')].find(node=>node.textContent.trim()===text);
async function click(node){assert.ok(node);await act(async()=>node.dispatchEvent(new MouseEvent('click',{bubbles:true})));await flush();await flush();}
async function change(node,value){assert.ok(node);await act(async()=>{Object.getOwnPropertyDescriptor(Object.getPrototypeOf(node),'value').set.call(node,value);node.dispatchEvent(new Event('input',{bubbles:true}));node.dispatchEvent(new Event('change',{bubbles:true}));});await flush();}

test('Running study performs only GETs and keeps unopened TEST metrics separate from sampled live epochs',async()=>{
 try{await mount('RUNNING');assert.equal(requests.length,2);assert.ok(requests.every(request=>(request.init.method||'GET')==='GET'));assert.match(container.textContent,/TRAIN 학습·VALIDATION · TEST 미개봉/);assert.match(container.textContent,/전체 훈련·Validation 선정이 끝나고/);assert.equal(button('선택 cohort·지평 실측 비교').disabled,true);assert.match(container.textContent,/현재 조회에서 확인한 epoch 점만/);assert.ok(container.querySelector('svg[aria-label="epoch / TRAIN-standardized MSE"]'));assert.equal(container.querySelector('.fst-pair-table'),null);assert.equal(container.textContent.includes(session.lab_token),false);
 }finally{await dispose();}
});

test('Completed study preserves local Validation selection, Macro/Micro distinction and honest plateau versus cap states',async()=>{
 try{await mount();assert.equal(requests.length,2);assert.match(container.textContent,/상한 도달 · 미수렴/);assert.match(container.textContent,/Validation plateau 확인/);assert.match(container.querySelector('.fst-policy').textContent,/Ridge-a10/);assert.match(container.querySelector('.fst-aggregate').textContent,/Macro RMSE는 cohort RMSE의 평균/);assert.ok(container.querySelector('.fst-best-marker'));
  await change(labelled('연구 집계 방식'),'micro');assert.match(container.querySelector('.fst-aggregate').textContent,/Micro는 모든 origin/);assert.match(container.querySelector('.fst-policy').textContent,/Ridge-a10/,'A lower TEST score must not replace the frozen Validation policy');
  await change(labelled('연구 관측소'),'DT_0014');await change(labelled('연구 계절'),'AUTUMN');assert.equal(labelled('연구 cohort').value,'DT_0014-2025-10');assert.match(container.querySelector('.fst-policy').textContent,/통영 · 2025-10/);assert.equal(requests.length,2,'Presentation filters must not generate writes or sessions');
 }finally{await dispose();}
});

test('User compare creates one isolated session, binds the report artifact and draws chosen Ridge/NN forecasts with exact values',async()=>{
 try{await mount();const run=button('선택 cohort·지평 실측 비교');await act(async()=>{run.dispatchEvent(new MouseEvent('click',{bubbles:true}));run.dispatchEvent(new MouseEvent('click',{bubbles:true}));});await flush();await flush();
  assert.equal(requests.filter(request=>request.url.pathname.endsWith('/sessions')).length,1);assert.equal(requests.filter(request=>request.url.pathname.endsWith('/compare')).length,1);const first=container.querySelector('.fst-pair-table tbody tr');assert.match(first.textContent,/21\.38/);assert.match(first.querySelectorAll('td')[3].textContent,/21\.123456/);assert.equal(first.querySelectorAll('td')[3].firstChild.textContent,'21.123456');assert.ok(button('CSV'));assert.ok(button('JSON'));assert.ok([...container.querySelectorAll('svg[aria-label]')].some(svg=>svg.getAttribute('aria-label').includes('잔차 =')));
  await change(labelled('연구 예측 지평'),'1');assert.equal(container.querySelector('.fst-pair-table'),null);await click(button('선택 cohort·지평 실측 비교'));assert.equal(requests.filter(request=>request.url.pathname.endsWith('/sessions')).length,1);assert.equal(requests.at(-1).body.horizon_minutes,1);assert.match(container.querySelector('.fst-pair-table tbody tr').querySelectorAll('td')[3].textContent,/99/,'Horizon-specific Ridge alpha must follow the frozen selector');assert.equal(window.localStorage.length,0);assert.equal(window.sessionStorage.length,0);assert.equal(container.textContent.includes(session.lab_token),false);
 }finally{await dispose();}
});

test('Invalid scope responses never become comparison charts and an aborted old horizon cannot replace the new one',async()=>{
 let mode='wrong',unblock;
 try{await mount('SUCCEEDED',(request,respond)=>{if(request.url.pathname.endsWith('/compare')){if(mode==='wrong')return json({...comparison(study,request.body.cohort_id,request.body.horizon_minutes),report_sha256:hash('0')});if(mode==='delayed')return new Promise(resolve=>{unblock=()=>resolve(respond());});}return respond();});await click(button('선택 cohort·지평 실측 비교'));assert.match(container.textContent,/선택 조건과 다릅니다/);assert.equal(container.querySelector('.fst-pair-table'),null);
  mode='delayed';await click(button('선택 cohort·지평 실측 비교'));await change(labelled('연구 예측 지평'),'1');await act(async()=>unblock());await flush();assert.equal(container.querySelector('.fst-pair-table'),null);mode='ok';await click(button('선택 cohort·지평 실측 비교'));assert.ok(container.querySelector('.fst-pair-table'));
 }finally{await dispose();}
});

test('Pending study list is shown as loading and a server error is never converted into zero studies',async()=>{
 let resolveList;
 try{await mount('RUNNING',(request,respond)=>request.url.pathname.endsWith('/studies')?new Promise(resolve=>{resolveList=()=>resolve(json({detail:{code:'UNAVAILABLE'}},503));}):respond());assert.match(container.textContent,/고정 연구와 실제 진행 상태를 조회/);assert.doesNotMatch(container.textContent,/등록된 계절 비교 연구가 없습니다/);await act(async()=>resolveList());await flush();assert.match(container.textContent,/503|UNAVAILABLE/);assert.doesNotMatch(container.textContent,/등록된 계절 비교 연구가 없습니다/);assert.equal(requests.some(request=>request.init.method==='POST'),false);
 }finally{await dispose();}
});

test('Seasonal comparison releases its empty session on unmount, including a late create response',async()=>{
 let releaseCreate;
 try{await mount('SUCCEEDED',(request,respond)=>request.url.pathname.endsWith('/sessions')?new Promise(resolve=>{releaseCreate=()=>resolve(respond());}):respond());
  await click(button('선택 cohort·지평 실측 비교'));
  const create=requests.find(request=>request.url.pathname.endsWith('/sessions'));assert.equal(create.init.signal,undefined,'Creation must remain owned after unmount');
  await dispose();await act(async()=>releaseCreate());await flush();
  assert.equal(requests.filter(request=>request.url.pathname.endsWith('/compare')).length,0);assert.equal(requests.filter(request=>request.url.pathname.endsWith('/close')).length,1);
 }finally{if(root)await dispose();}
});

test('Seasonal comparison closes one reused empty capability and ignores cleanup network failure',async()=>{
 try{await mount('SUCCEEDED',(request,respond)=>{if(request.url.pathname.endsWith('/close'))throw new Error('Synthetic close network failure');return respond();});await click(button('선택 cohort·지평 실측 비교'));await click(button('선택 cohort·지평 실측 비교'));await dispose();await flush();assert.equal(requests.filter(request=>request.url.pathname.endsWith('/sessions')).length,1);assert.equal(requests.filter(request=>request.url.pathname.endsWith('/close')).length,1);
 }finally{if(root)await dispose();}
});
